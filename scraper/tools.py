import re
import asyncio
import random
from playwright.async_api import Page


def generate_quantity_variants(quantity_str: str) -> list[str]:
    ''' przyjmuje string z wartoscia jedonstka i tworzy wszystkie potencjalne sposoby zapisania tej pojemnosci '''

    match = re.match(r'^\s*([\d.,\s]+?)\s*([a-zA-Z]+(?:\^?2)?)\s*$', quantity_str.lower())
    
    if not match:
        return [quantity_str]
        
    num_str, unit = match.groups()
    num_str = num_str.strip()
    
    
    clean = re.sub(r'[^\d.,]', '', num_str)
    last_dot = clean.rfind('.')
    last_comma = clean.rfind(',')
    
    try:
        if last_dot == -1 and last_comma == -1:
            val = float(clean)
        elif last_dot > last_comma:
            val = float(clean.replace(',', ''))
        else:
            val = float(clean.replace('.', '').replace(',', '.'))
    except ValueError:
        return [quantity_str]
        
    categories = {
        'volume': {'ml': 1, 'l': 1000},
        'mass': {'g': 1, 'kg': 1000, 'dag': 10, 'mg': 0.001},
        'area': {'m2': 1, 'm^2': 1, 'a': 100, 'ha': 10000} 
    }
    
    target_category = None
    for cat, units in categories.items():
        if unit in units:
            target_category = cat
            break
            
    variants = set() 
    
    if target_category:
        base_value = val * categories[target_category][unit]
        
        for target_unit, multiplier in categories[target_category].items():
            new_val = base_value / multiplier
            
            if new_val.is_integer():
                formatted_val = str(int(new_val))
            else:
                formatted_val = f"{new_val:.4f}".rstrip('0').rstrip('.')
                
            val_dot = formatted_val
            val_comma = formatted_val.replace('.', ',')
            
            variants.add(f"{val_dot}{target_unit}")
            variants.add(f"{val_dot} {target_unit}")
            variants.add(f"{val_comma}{target_unit}")
            variants.add(f"{val_comma} {target_unit}")
            
            if target_unit == 'l':
                variants.add(f"{val_dot}L")
                variants.add(f"{val_dot} L")
                variants.add(f"{val_comma}L")
                variants.add(f"{val_comma} L")
    else:
        formatted_val = str(int(val)) if val.is_integer() else str(val)
        val_dot = formatted_val
        val_comma = formatted_val.replace('.', ',')
        
        variants.add(f"{val_dot}{unit}")
        variants.add(f"{val_dot} {unit}")
        variants.add(f"{val_comma}{unit}")
        variants.add(f"{val_comma} {unit}")

    return sorted(list(variants))



# rozbicie wariantu pojemnosci na liczbe i jednostke, np. "0,5 l" -> ("0,5", "l")
_QUANTITY_SPLIT_RE = re.compile(r'^(\d+(?:[.,]\d+)?)\s*(\S.*?)$')

# co moze stac tuz PRZED trafieniem, zeby uznac je za inna pojemnosc lub zestaw:
_BEFORE_NUMBER_RE = re.compile(r'\d[.,]?$')                              # "25l", "0,5l", "1.5l"
_BEFORE_MULTIPLIER_RE = re.compile(r'(?:\d\s*|(?<![^\W\d_]))[x×*]\s*$')  # "4x 5l", "4 x 5l", " x 5l" (ale nie "maxx 5l")
_BEFORE_RANGE_RE = re.compile(r'\d\s*[-–—]\s*$')                         # "1-5l", "1 – 5 l"

# dozwolone rozwiniecia jednostki, np. "5 litrów", "500 gramów", "500 gr", "50 tysięcy"
_UNIT_WORD_SUFFIX = {'l': r'(?:itr\w*)?', 'g': r'(?:ram\w*|r)?', 'tys': r'(?:i[eę]c\w*)?'}

# jednostki zapisywane w sklepach na kilka sposobow, np. "50 tys" / "50 TYŚ"
_UNIT_ALTERNATIVES = {'tys': r'ty[sś]'}


def _quantity_pattern(variant: str) -> re.Pattern | None:
    """ buduje regex dla jednego wariantu: liczba, opcjonalne spacje, jednostka, a za nia nie litera """

    match = _QUANTITY_SPLIT_RE.match(variant)
    if not match:
        return None

    number, unit = match.groups()
    return re.compile(
        re.escape(number) + r'\s*' + _UNIT_ALTERNATIVES.get(unit, re.escape(unit)) + _UNIT_WORD_SUFFIX.get(unit, '') + r'(?![^\W\d_])'
    )


def quantity_matches(text: str, quantity_variants: list[str]) -> bool:
    """ sprawdza czy tekst zawiera szukana pojemnosc jako samodzielna wartosc
        (nie czesc innej liczby, ulamka, zestawu "4x" ani zakresu "1-5") """

    text_lower = text.lower()
    variants = {q.lower().strip() for q in quantity_variants if q and q.strip()}

    for variant in variants:
        pattern = _quantity_pattern(variant)

        # wariant bez liczby (np. "duży") - zwykle wyszukiwanie fragmentu tekstu
        if pattern is None:
            if variant in text_lower:
                return True
            continue

        # wystarczy jedno poprawne wystapienie, np. "Olej 1L (karton 12 x 1L)"
        for occurrence in pattern.finditer(text_lower):
            before = text_lower[:occurrence.start()]
            if _BEFORE_NUMBER_RE.search(before) or _BEFORE_MULTIPLIER_RE.search(before) or _BEFORE_RANGE_RE.search(before):
                continue
            return True

    return False


# dowolna pojemnosc/ilosc w tekscie, np. "10L", "0,5 l", "200g", "50 tyś", "20 ha"
_ANY_QUANTITY_RE = re.compile(r'\d+(?:[.,]\d+)?\s*(?:ml|l|kg|g|dag|ty[sś]|ha)(?![^\W\d_])')


def mentions_quantity(text: str) -> bool:
    """ sprawdza czy w tekscie jest jakakolwiek pojemnosc (np. w tytule wyniku wyszukiwania) """

    return bool(_ANY_QUANTITY_RE.search(text.lower()))


# pierwsza liczba wygladajaca na cene:
#  1) "1,234.56"            - przecinek jako separator tysiecy, kropka dziesietna
#  2) "1 234,56" / "1.234"  - spacja lub kropka jako separator tysiecy
#  3) "12,99" / "12.99" / "12"
_PRICE_RE = re.compile(
    r'\d{1,3}(?:,\d{3})+\.\d{1,2}(?!\d)'
    r'|\d{1,3}(?:[ \u00a0\u202f.]\d{3})+(?:,\d{1,2})?(?!\d)'
    r'|\d+(?:[.,]\d{1,2})?(?!\d)'
)


def parse_price(price_text: str) -> float | None:
    """ formatuje string ceny zapisany w różnych formach; bierze pierwsza cene z tekstu """

    if not price_text:
        return None

    match = _PRICE_RE.search(price_text)
    if not match:
        return None

    raw = match.group(0)

    if re.fullmatch(r'\d{1,3}(?:,\d{3})+\.\d{1,2}', raw):
        clean = raw.replace(',', '')
    else:
        # spacje i kropki to separatory tysiecy (alternatywa 2) albo kropka dziesietna (alternatywa 3)
        if re.search(r'[ \u00a0\u202f]', raw) or re.fullmatch(r'\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?', raw):
            raw = re.sub(r'[ \u00a0\u202f.]', '', raw)
        clean = raw.replace(',', '.')

    try:
        return float(clean)
    except ValueError:
        return None



async def fake_scroll(page: Page, max_scrolls: int = 10, delay_between: float = 0.5):
    """wykonuje falszywy scroll na stronie Page"""
    for _ in range(max_scrolls):
        #scroll distance
        scroll_distance = random.randint(100, 400)
        scroll_distance2 = random.randint(100, 800)
        
        await asyncio.sleep(delay_between + random.uniform(0.2, 1.2))
        
        await page.evaluate(f"window.scrollBy(0, {scroll_distance2})")
        
        
        
        await asyncio.sleep(delay_between + random.uniform(0.1, 0.7))
        # losuje kierunek
        if random.random() > 0.1:
            await page.evaluate(f"window.scrollBy(0, {scroll_distance})")
        else:
            await page.evaluate(f"window.scrollBy(0, -{scroll_distance})")
        
        # falszywe czekanie
        await asyncio.sleep(delay_between + random.uniform(0.2, 1.1))
        
        
async def fake_hover(page: Page, selector: str = None, duration: float = None):
    """ najezdza myszka na stronie Page na element selector lub na losowe miejsce"""

    if selector:
        # znajdz selektor
        element = await page.query_selector(selector)
        
        await asyncio.sleep(duration or random.uniform(0.2, 0.5))
        if element:
            box = await element.bounding_box()
            if box:
                # najedz na losowe miejsce 
                x = box['x'] + random.uniform(10, box['width'] - 10)
                y = box['y'] + random.uniform(10, box['height'] - 10)
                await page.mouse.move(x, y)
                
                # pozostan
                hover_time = duration or random.uniform(0.5, 2.5)
                await asyncio.sleep(hover_time)
                return True
    else:
        # najedz na losowe miejsce
        viewport = await page.evaluate("({width: window.innerWidth, height: window.innerHeight})")
        x = random.randint(50, viewport['width'] - 50)
        y = random.randint(50, viewport['height'] - 50)
        await page.mouse.move(x, y)
        return True
    return False
