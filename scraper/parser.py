from bs4 import BeautifulSoup
import re
from scraper.tools import parse_price


# wyrazne oznaczenia ceny netto: "netto", "bez VAT", "nie zawiera VAT", "+ VAT", "+23% VAT", "excl. VAT"
_NETTO_RE = re.compile(r'netto|bez\s*vat|nie\s*zawiera\s*vat|\+\s*(?:\d+\s*%\s*)?vat|excl\.?\s*vat')


def extract_product_data(html: str, shop_config: dict) -> dict:
    """ wyciąga informacje z HTML """

    result = {"price": None, "tax_info": None, "is_available": False}
    
    if not html:
        return result
        
    soup = BeautifulSoup(html, "html.parser")
    selectors = shop_config["selectors"]
        

    # zebranie ceny (puste selektory traktujemy jak brak selektora)
    price_selectors = selectors.get("product_price") or []
    if isinstance(price_selectors, str):
        price_selectors = [price_selectors]

    price_element = None
    for price_selector in price_selectors:
        if not price_selector:
            continue
        price_element = soup.select_one(price_selector)
        if price_element:
            break

    if price_element:
        # parse_price zwraca None, gdy w tekscie nie ma ceny (np. "Zapytaj o cenę")
        result["price"] = parse_price(price_element.get_text(strip=True))

    # sprawdzenie czy cena jest netto/brutto
    # netto tylko przy wyraznym oznaczeniu netto (i braku slowa "brutto");
    # w kazdym innym przypadku (brak selektora, brak elementu, niejasny tekst) zakladamy brutto
    result["tax_info"] = "brutto"
    if selectors.get("product_tax"):
        tax_element = soup.select_one(selectors["product_tax"])
        if tax_element:
            tax_text = tax_element.get_text(" ", strip=True).lower()
            if "brutto" not in tax_text and _NETTO_RE.search(tax_text):
                result["tax_info"] = "netto"

    # sprawdzenie dostepnosci
    availability_selector = selectors.get("product_availability")
    available_string = (selectors.get("available_string") or "").lower()
    unavailable_string = (selectors.get("unavailable_string") or "").lower()

    if availability_selector and (available_string or unavailable_string):
        availability_element = soup.select_one(availability_selector)
        if availability_element:
            availability_text = availability_element.get_text(strip=True).lower()

            if unavailable_string and unavailable_string in availability_text:
                # jawny komunikat o niedostepnosci ma pierwszenstwo
                result["is_available"] = False
            elif available_string:
                result["is_available"] = available_string in availability_text
            else:
                # skonfigurowano tylko unavailable_string i nie wystapil
                result["is_available"] = True
        else:
            # brak elementu z dostepnoscia na stronie -> zakladamy, ze produkt jest dostepny
            result["is_available"] = True
    else:
        result["is_available"] = True

    return result
