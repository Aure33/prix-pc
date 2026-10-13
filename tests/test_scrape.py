import os
import re
import unittest

from prixpc import scrape

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def fixture(name):
    with open(os.path.join(FIX, name)) as f:
        return f.read()


class ParsePrice(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(scrape.parse_price("539.95"), 539.95)
        self.assertEqual(scrape.parse_price("1 234,56 €"), 1234.56)
        self.assertEqual(scrape.parse_price("1.234,56"), 1234.56)
        self.assertEqual(scrape.parse_price("1,234.56"), 1234.56)
        self.assertEqual(scrape.parse_price(433), 433.0)
        self.assertIsNone(scrape.parse_price("0"))
        self.assertIsNone(scrape.parse_price(""))
        self.assertIsNone(scrape.parse_price(None))
        self.assertIsNone(scrape.parse_price(True))


class MerchantPages(unittest.TestCase):
    """Blocs JSON-LD réels (09/10/2026), réduits au strict nécessaire."""

    def test_each_merchant(self):
        cases = {
            "ldlc.html": (539.95, True),
            "materiel.html": (569.95, True),
            "topachat.html": (516.99, True),
            "alternate.html": (433.0, True),
            "rueducommerce.html": (493.99, True),
            "alternate_rupture.html": (927.0, False),
        }
        for name, (price, stock) in cases.items():
            with self.subTest(name):
                res = scrape.parse(fixture(name))
                self.assertEqual(res["price"], price)
                self.assertEqual(res["in_stock"], stock)
                self.assertTrue(res["name"])


def page(ld):
    return f'<html><head><title>T</title><script type="application/ld+json">{ld}</script></head></html>'


class JsonLdShapes(unittest.TestCase):
    def test_graph_and_aggregate_offer(self):
        ld = ('{"@context":"https://schema.org","@graph":[{"@type":"WebPage"},'
              '{"@type":"Product","name":"X","offers":{"@type":"AggregateOffer","lowPrice":"99,90",'
              '"priceCurrency":"EUR","availability":"https://schema.org/InStock"}}]}')
        self.assertEqual(scrape.parse(page(ld)), {"name": "X", "price": 99.9, "in_stock": True, "shipping": None})

    def test_marketplace_prefers_cheapest_available(self):
        ld = ('{"@type":"Product","name":"X","offers":['
              '{"@type":"Offer","price":"80","availability":"OutOfStock"},'
              '{"@type":"Offer","price":"95","availability":"InStock"},'
              '{"@type":"Offer","price":"110","availability":"InStock"}]}')
        self.assertEqual(scrape.parse(page(ld))["price"], 95.0)

    def test_all_out_of_stock_keeps_lowest(self):
        ld = '{"@type":"Product","name":"X","offers":[{"price":"80","availability":"SoldOut"}]}'
        res = scrape.parse(page(ld))
        self.assertEqual((res["price"], res["in_stock"]), (80.0, False))

    def test_unknown_availability_and_other_currency(self):
        ld = ('{"@type":"Product","name":"X","offers":[{"price":"70","priceCurrency":"USD"},'
              '{"price":"75","priceCurrency":"EUR"}]}')
        self.assertEqual(scrape.parse(page(ld)), {"name": "X", "price": 75.0, "in_stock": None, "shipping": None})

    def test_skips_broken_block_then_meta_fallback(self):
        html = ('<title>Fiche</title><script type="application/ld+json">{oops</script>'
                '<meta itemprop="price" content="123.45">')
        self.assertEqual(scrape.parse(html)["price"], 123.45)

    def test_no_price_raises(self):
        with self.assertRaises(scrape.ParseError):
            scrape.parse("<title>Just a moment...</title>")


class Merchants(unittest.TestCase):
    def test_merchant_of(self):
        self.assertEqual(scrape.merchant_of("https://www.ldlc.com/fiche/PB1.html"), "LDLC")
        self.assertEqual(scrape.merchant_of("https://www.alternate.fr/x/html/product/1"), "Alternate")
        self.assertEqual(scrape.merchant_of("https://shop.example.com/p"), "shop.example.com")


class ForeignPages(unittest.TestCase):
    """Extraits réels (13/10/2026) d'Amazon, Jacob et Arlt, balisage d'origine conservé."""

    def test_amazon_sold_by_amazon_delivered_in_france(self):
        res = scrape.parse(fixture("amazon_it.html"), "https://www.amazon.it/dp/B0DKFMSMYK")
        self.assertEqual((res["price"], res["in_stock"], res["shipping"]), (436.0, True, 4.61))
        self.assertIn("9800X3D", res["name"])

    def test_amazon_third_party_only_is_not_an_offer(self):
        res = scrape.parse(fixture("amazon_de_tiers.html"), "https://www.amazon.de/dp/B0DKFMSMYK")
        self.assertEqual((res["price"], res["in_stock"]), (None, False))

    def test_amazon_other_seller_is_not_an_offer(self):
        html = fixture("amazon_it.html").replace('offer-display-feature-text-message">Amazon',
                                                 'offer-display-feature-text-message">TechShop24')
        self.assertIsNone(scrape.parse(html, "https://www.amazon.it/dp/X")["price"])

    def test_amazon_abroad_must_be_served_for_france(self):
        html = fixture("amazon_it.html").replace("Francia", "Milano 20121")
        with self.assertRaises(scrape.ParseError):
            scrape.parse(html, "https://www.amazon.it/dp/X")
        # Amazon.fr est en France : pas besoin de l'adresse
        self.assertEqual(scrape.parse(html, "https://www.amazon.fr/dp/X")["price"], 436.0)

    def test_amazon_free_delivery_and_captcha(self):
        html = re.sub(r'data-csa-c-delivery-price="[^"]*"', 'data-csa-c-delivery-price="GRATUITE"',
                      fixture("amazon_it.html"))
        self.assertEqual(scrape.parse(html, "https://www.amazon.fr/dp/X")["shipping"], 0.0)
        with self.assertRaises(RuntimeError):
            scrape.parse('<form action="/errors/validateCaptcha">', "https://www.amazon.de/dp/X")

    def test_jacob_stock_from_delivery_block(self):
        html = fixture("jacob.html")
        res = scrape.parse(html, "https://www.jacob.de/produkt/x/")
        self.assertEqual((res["price"], res["in_stock"]), (446.45, True))
        self.assertFalse(scrape.parse(html.replace("100 Stück verfügbar", "0 Stück verfügbar"),
                                      "https://www.jacob.de/produkt/x/")["in_stock"])

    def test_arlt_stock_from_microdata(self):
        html = fixture("arlt.html")
        res = scrape.parse(html, "https://www.arlt.com/x.html")
        self.assertEqual((res["price"], res["in_stock"]), (949.99, True))
        self.assertFalse(scrape.parse(html.replace("InStock", "OutOfStock"), "https://www.arlt.com/x.html")["in_stock"])

    def test_merchant_names(self):
        self.assertEqual(scrape.merchant_of("https://www.amazon.de/dp/X"), "Amazon.de")
        self.assertEqual(scrape.merchant_of("https://www.amazon.fr/dp/X"), "Amazon.fr")
        self.assertEqual(scrape.merchant_of("https://www.jacob.de/produkt/x/"), "Jacob")
        self.assertEqual(scrape.merchant_of("https://www.arlt.com/x.html"), "Arlt")
