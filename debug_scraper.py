import asyncio
from playwright.async_api import async_playwright

async def debug_computrabajo():
    print("🔍 Debuggeando Computrabajo...\n")
    
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=['--no-sandbox'])
        page = await browser.new_page()
        
        url = "https://www.computrabajo.com.co/trabajo-de-analista-de-datos-en-medellin"
        print(f"URL: {url}\n")
        
        await page.goto(url, wait_until="domcontentloaded", timeout=30000)
        await asyncio.sleep(3)
        
        # Guardar HTML para inspeccionar
        content = await page.content()
        with open("/app/debug_computrabajo.html", "w") as f:
            f.write(content)
        
        # Buscar diferentes selectores
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(content, 'html.parser')
        
        print("Probando selectores:")
        
        selectors = [
            'article.box_offer',
            'div.bRS',
            'div.box_offer',
            'a[href*="/oferta-de-trabajo"]',
            'div.iO',
            'article',
            'div.job-item',
            'li.job-item',
            '.base-card',
            'div[data-job]',
        ]
        
        for sel in selectors:
            found = soup.select(sel)
            if found:
                print(f"  ✅ '{sel}': {len(found)} elementos")
            else:
                print(f"  ❌ '{sel}': 0 elementos")
        
        # Mostrar primeros elementos con clase
        print("\n📋 Primeros divs con clase:")
        for div in soup.select('div[class]')[:10]:
            classes = div.get('class', [])
            text = div.get_text(strip=True)[:50]
            print(f"  - {classes}: {text}...")
        
        # Buscar títulos de trabajo
        print("\n📋 Posibles títulos de trabajo:")
        for elem in soup.select('h2, h3, a[href*="oferta"], a[href*="trabajo"]')[:10]:
            text = elem.get_text(strip=True)[:60]
            href = elem.get('href', '')[:50]
            print(f"  - {text} | {href}")
        
        await browser.close()
        print("\n✅ HTML guardado en /app/debug_computrabajo.html")

asyncio.run(debug_computrabajo())
