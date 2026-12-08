A web scraper collecting information about prices and availability of selected products in different online stores.

Run:
1. copy data/products_to_search.json.example to data/products_to_search.json and fill it with info about desired products; the "ean" field is optional (one code or a list of codes)
2. copy config.py.example to config.py and fill it with your USER_AGENTS (a list, one is picked at random per store) and a name, URL, "slow" delay multiplier, "ean_search" flag and CSS selectors to stores (empty selectors are treated as not set)

A product is searched by EAN first when it has an "ean" and its store has "ean_search": True; if no EAN gives a result that passes validation, the store is searched by the product name as before.
3. python main.py


 available flags:
 
 -l, --log-all              append results to the master file data/all_results.csv
 
 -s, --shops [list of stores]       search only selected stores

 -p, --products [list of products]  search only selected products (by ID or a fragment of the name)

 --headed                   run the browser with a visible window (disables headless mode)
