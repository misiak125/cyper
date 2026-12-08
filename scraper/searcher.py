import urllib.parse
from urllib.parse import urlparse
from playwright.async_api import Page, TimeoutError as PlaywrightTimeoutError, Error as PlaywrightError
from thefuzz import fuzz
from scraper.tools import generate_quantity_variants, quantity_matches, mentions_quantity, fake_scroll
import logging
import asyncio
import random


# ile czekamy na pojawienie sie wynikow wyszukiwania, zanim uznamy liste za pusta
RESULTS_TIMEOUT_MS = 5000

# minimalna zgodnosc fuzzy, ponizej ktorej odrzucamy wynik
MIN_SCORE = 5


def rate_title(title: str, product: dict, selectors: dict, possible_quantities: list[str]) -> tuple[int, int] | None:
    """ ocenia tytul (wyniku wyszukiwania lub strony produktu) wzgledem szukanego produktu;
        zwraca (quantity_rank, score) albo None, gdy tytul nie przechodzi walidacji """

    title_lower = title.lower()

    #ustawienie wymagania pojemnosci
    # sklep bez wariantow: pojemnosc musi byc w tytule
    # sklep z wariantami: kolejnosc wyboru (czesc sklepow ma i warianty, i osobne strony dla kazdej pojemnosci):
    #   2 - szukana pojemnosc w tytule, 1 - brak pojemnosci w tytule (warianty na stronie), 0 - inna pojemnosc w tytule
    quantity_rank = 2
    if product.get("quantity", "") != "":
        if quantity_matches(title, possible_quantities):
            quantity_rank = 2
        elif not selectors.get("quantity_button"):
            return None
        elif mentions_quantity(title):
            quantity_rank = 0
        else:
            quantity_rank = 1

    #wykluczenie wynikow bez wymaganych slow oraz zawierajacych wykluczone slowa
    exclude_words = product.get("exclude_words", [])
    required_words = product.get("required_words", [])

    if exclude_words and any(bad.lower() in title_lower for bad in exclude_words):
        return None

    if required_words and not all(good.lower() in title_lower for good in required_words):
        return None

    #ocena fuzzy search
    target_name = product["name"] + " " + product.get("quantity", "")
    score = fuzz.token_sort_ratio(target_name.lower(), title_lower)

    if score <= MIN_SCORE:
        return None

    return quantity_rank, score


def _comparable_url(url: str) -> tuple:
    """ sprowadza URL do postaci, w ktorej mozna porownac dwa adresy (bez www, ukosnika na koncu, kolejnosci parametrow i kotwicy) """

    parsed = urlparse(url)
    netloc = parsed.netloc.lower().removeprefix("www.")
    query = sorted(urllib.parse.parse_qsl(parsed.query, keep_blank_values=True))
    return netloc, parsed.path.rstrip("/"), query


async def detect_product_page(page: Page, search_url: str, product: dict, selectors: dict,
                              possible_quantities: list[str], log_prefix: str = "") -> tuple[str, str, int] | None:
    """ sprawdza, czy wyszukiwarka przekierowala od razu na strone produktu (czesc sklepow tak robi, gdy jest tylko jeden wynik);
        wymaga selektora product_title w konfiguracji sklepu; zwraca (url, tytul, zgodnosc) albo None """

    title_selector = selectors.get("product_title")
    if not title_selector:
        return None

    # bez przekierowania to nadal strona wyszukiwania (np. "brak wynikow" z polecanymi produktami)
    if _comparable_url(page.url) == _comparable_url(search_url):
        return None

    # strone produktu rozpoznajemy tylko po widocznym tytule produktu
    # (cena moze nalezec do polecanego produktu, a przy niedostepnym produkcie moze jej w ogole nie byc)
    title_locator = page.locator(title_selector).first
    if await title_locator.count() == 0 or not await title_locator.is_visible():
        return None

    title = (await title_locator.inner_text()).strip()
    if not title:
        return None

    # produkt z przekierowania przechodzi te same filtry co wynik z listy
    rating = rate_title(title, product, selectors, possible_quantities)
    if rating is None:
        logging.info(f"{log_prefix} Wyszukiwarka przekierowała na stronę produktu '{title}', ale nie przeszedł on walidacji: {page.url}")
        return None

    return page.url, title, rating[1]


def get_product_eans(product: dict) -> list[str]:
    """ zwraca kody EAN produktu"""

    raw = product.get("ean")
    if not raw:
        return []
    if not isinstance(raw, list):
        raw = [raw]

    eans = []
    for code in raw:
        code = str(code).strip()
        if code and code not in eans:
            eans.append(code)
    return eans


async def find_product_url(page: Page, shop_name: int, shop_config: dict, product: dict, max_retries: int = 3) -> str | None:
    """ szuka produktu najpierw po kodach EAN (gdy produkt je ma, a sklep ma wlaczone "ean_search"), a potem po nazwie """

    log_prefix = f"[{shop_name}][{product['name']}]"

    if shop_config.get("ean_search"):
        for ean in get_product_eans(product):
            url = await search_product(page, shop_name, shop_config, product, ean, max_retries)
            if url:
                logging.info(f"{log_prefix} Znaleziono po kodzie EAN {ean}")
                return url

            logging.info(f"{log_prefix} Brak pasującego wyniku dla kodu EAN {ean}")
            # pauza przed kolejnym zapytaniem do tego samego sklepu
            await asyncio.sleep(shop_config.get("slow", 1) * random.uniform(2, 4))

    return await search_product(page, shop_name, shop_config, product, product["name"], max_retries)


async def search_product(page: Page, shop_name: int, shop_config: dict, product: dict, query: str, max_retries: int = 3) -> str | None:
    """Wchodzi na wyszukiwarkę z podanym zapytaniem (nazwa lub EAN), filtruje i używa Fuzzy Matchingu do wyboru najlepszego linku."""

    product_name = product["name"]
    query_encoded = urllib.parse.quote_plus(query)
    search_url = shop_config["search_url_template"].format(query_encoded)


    selector = shop_config["selectors"]["search_result_link"]
    selectors = shop_config["selectors"]
    possible_quantities = generate_quantity_variants(product.get("quantity", ""))

    for attempt in range(1, max_retries + 1):
        try:
            logging.info(f"[{shop_name}][{product_name}]Ładowanie wyszukiwarki (Próba {attempt}/{max_retries}) dla: {query}")
            
            # wejscie na strone wyszukiwania
            await page.goto(search_url, wait_until="domcontentloaded", timeout=15000)
            
            await fake_scroll(page, 1, shop_config.get("slow", 1)*2)
            
            #zebranie listy tytułów za pomocą selektora klasy
            try:
                # wyszukujemy kafelki wynikowe
                # czas na wyrenderowanie wynikow (niezalezny od "slow", ktory sluzy tylko do omijania rate limiterow)
                await page.wait_for_selector(selector, timeout=RESULTS_TIMEOUT_MS)
                elements = await page.locator(selector).all()
            except PlaywrightTimeoutError:
                # brak listy - sklep mogl przekierowac od razu na strone jedynego znalezionego produktu
                redirected = await detect_product_page(page, search_url, product, selectors, possible_quantities, f"[{shop_name}][{product_name}]")
                if redirected:
                    product_page_url, product_page_title, product_page_score = redirected
                    logging.info(f"[{shop_name}][{product_name}] Wyszukiwarka przekierowała od razu na stronę produktu: '{product_page_title}' (Zgodność: {product_page_score}%)")
                    return product_page_url

                logging.info(f"[{shop_name}][{product_name}] Strona wczytana, ale nie znaleziono produktów (Pusta lista).")
                return None 
            
            best_match_url = None
            best_match_title = ""
            best_score = 0
            best_quantity_rank = -1
            
            for element in elements:

                title = await element.inner_text()

                rating = rate_title(title, product, selectors, possible_quantities)
                if rating is None:
                    continue
                quantity_rank, score = rating
                
                # nadpisanie lidera (pasujaca pojemnosc wazniejsza niz wynik fuzzy)
                if (quantity_rank, score) > (best_quantity_rank, best_score):
                    url = await element.evaluate("node => { const a = node.closest('a'); return a ? a.href : null; }")
                    # wynik bez linku nie moze zablokowac slabszych wynikow, ktore link maja
                    if not url:
                        continue
                    best_score = score
                    best_quantity_rank = quantity_rank
                    best_match_url = url
                    best_match_title = title.strip()
                    
            # formatowanie url
            if best_match_url:
                logging.info(f"[{shop_name}][{product_name}] Najlepsze dopasowanie: '{best_match_title}' (Zgodność: {best_score}%)")
                
                if not best_match_url.startswith("http"):
                    parsed_uri = urlparse(search_url)
                    domain = f"{parsed_uri.scheme}://{parsed_uri.netloc}"
                    best_match_url = domain + best_match_url if best_match_url.startswith("/") else domain + "/" + best_match_url
                    
                return best_match_url
                
            logging.info(f"[{shop_name}][{product_name}]Żaden wynik nie przeszedł walidacji dla: {query}")
            return None
            
        # złapanie nie wczytania strony 
        except PlaywrightTimeoutError:
            logging.warning(f"[{shop_name}][{product_name}][Timeout] Wyszukiwarka w sklepie długo nie odpowiada (Próba {attempt}/{max_retries}).")
        except PlaywrightError as e:
            # bledy sieci/przegladarki ponawiamy; bledy w kodzie (KeyError itp.) leca wyzej z prawdziwym tracebackiem
            logging.error(f"[{shop_name}][{product_name}][Błąd] Problem z przeglądarką przy wyszukiwaniu (Próba {attempt}/{max_retries}): {e}")
            
        # odczekanie i ponowienie proby wczytania
        if attempt < max_retries:
            wait_time = attempt * 2
            logging.info(f"[{shop_name}][{product_name}]Ponawiam połączenie z wyszukiwarką za {wait_time}s...")
            await asyncio.sleep(wait_time)

    logging.error(f"[{shop_name}][{product_name}][KRYTYCZNE] Wyszukiwarka dla zapytania '{query}' jest całkowicie niedostępna po {max_retries} próbach.")
    raise PlaywrightTimeoutError("Wyczerpano limit prób połączenia ze sklepem.")
