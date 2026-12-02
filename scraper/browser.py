from playwright.async_api import Page, TimeoutError as PlaywrightTimeoutError, Error as PlaywrightError
from scraper.tools import generate_quantity_variants, quantity_matches, fake_hover
import logging
import random
import asyncio

async def fetch_html(page: Page, url: str, shop_name: int, shop_config: dict, product: dict, max_retries: int = 3) -> str:
    """ wchodzi na podany URL, klika odpowiednią pojemność i zwraca wyrenderowany HTML strony """

    for attempt in range(1, max_retries + 1):
        try:
            #wejscie na strone
            await page.goto(url, wait_until="domcontentloaded", timeout=15000)

            selectors = shop_config["selectors"]


            #ustawienie odpowiedniej pojemnosci
            if product.get("quantity", "") != "" and selectors.get("quantity_button"):

                quantity_selector = selectors["quantity_button"]
                quantities = await page.locator(quantity_selector).all()
                quantities_to_remove = []
                searched_quantity_values = generate_quantity_variants(product["quantity"])

                for quantity in reversed(quantities):
                    quantity_value = await quantity.inner_text()
                    if quantity_matches(quantity_value, searched_quantity_values):
                            #klikamy element jeśli pasuje
                        try: 
                            await quantity.evaluate("node => node.click()")
                        except PlaywrightError:
                            # element nie jest klikalny / nie jest <option> - probujemy drugiej metody
                            pass

                        try: 
                            await quantity.evaluate("""option_node => {
                            
                                const select_node = option_node.closest('select');
                                
                                select_node.value = option_node.value;
                                
                                select_node.dispatchEvent(new Event('change', { bubbles: true }));
                            }""")
                        except PlaywrightError:
                            pass
                        
                        await page.wait_for_timeout(1500)

                        
                    else:
						#usuwamy element jesli nie pasuje
                        quantities_to_remove.append(quantity)

                    
                if len(quantities) == len(quantities_to_remove) and len(quantities) != 0: 
                    return ""
                    
                if selectors.get("product_title") and len(quantities) == 0:
                    this_product_title_locator = page.locator(selectors["product_title"]).first
                    
                    if await this_product_title_locator.count() > 0:
                        this_product_title = await this_product_title_locator.inner_text()
                    else:
                        this_product_title = ""
                        
                    if not quantity_matches(this_product_title, searched_quantity_values):
                        return ""
                        
                await fake_hover(page, selectors["quantity_button"])

                for quantity in quantities_to_remove:
                    await quantity.evaluate("node => node.remove()")
            
            # zwrócenie html
            html_content = await page.content()
            
                        
            return html_content
        
        #łapiemy niewczytanie strony
        except PlaywrightTimeoutError:
            logging.warning(f"[{shop_name}][Timeout] Próba {attempt}/{max_retries} wczytania strony nieudana: {url}")
        except PlaywrightError as e:
            # tylko bledy sieci/przegladarki ponawiamy; bledy w kodzie leca wyzej z prawdziwym tracebackiem
            logging.warning(f"[{shop_name}][Błąd sieci] Próba {attempt}/{max_retries} nieudana dla {url} | Powód: {e}")

        await asyncio.sleep(random.uniform(2, 3))
    raise PlaywrightTimeoutError("Wyczerpano limit prób połączenia ze sklepem.")
