
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import urljoin, quote

import requests
from bs4 import BeautifulSoup

BASE_URL = "https://www.vinted.es"
SEARCH_FILE = Path("searches.json")
STATE_FILE = Path("seen.json")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
}


def get_products(search):
    response = requests.get(
        search["url"],
        headers=HEADERS,
        timeout=30
    )
    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")
    products = {}

    cards = soup.select(
        'div[data-testid^="product-item-id-"]'
    )

    for card in cards:
        test_id = card.get("data-testid", "")
        match = re.search(r"product-item-id-(\d+)", test_id)

        if not match:
            continue

        product_id = match.group(1)
        link = card.select_one('a[href*="/items/"]')

        if not link:
            continue

        href = link.get("href", "").split("?")[0]
        url = urljoin(BASE_URL, href)

        image = card.select_one("img[alt]")
        raw_title = (
            link.get("title")
            or (image.get("alt") if image else "")
            or ""
        ).strip()

        title = re.split(
            r",\s*estado:",
            raw_title,
            maxsplit=1,
            flags=re.IGNORECASE
        )[0].strip()

        price_match = re.search(
            r"(\d+(?:[.,]\d{2})?)\s*€",
            raw_title
        )

        price = (
            price_match.group(1).replace(".", ",") + " €"
            if price_match else "Precio no disponible"
        )

        products[product_id] = {
            "id": product_id,
            "title": title or "Anuncio de Vinted",
            "price": price,
            "url": url,
            "search": search["name"]
        }

    print(
        f'{search["name"]}: '
        f'{len(products)} anuncios encontrados'
    )

    return products


def send_notification(topic, product):
    topic_url = (
        "https://ntfy.sh/" + quote(topic, safe="")
    )

    message = (
        f'{product["title"]}\n'
        f'Precio: {product["price"]}\n'
        f'Búsqueda: {product["search"]}'
    )

    response = requests.post(
        topic_url,
        data=message.encode("utf-8"),
        headers={
            "Title": "Nuevo anuncio de 5SOS en Vinted",
            "Click": product["url"],
            "Priority": "high"
        },
        timeout=20
    )

    response.raise_for_status()
    print("Notificación enviada:", product["id"])


def main():
    topic = os.environ.get("NTFY_TOPIC")

    if not topic:
        raise RuntimeError("Falta el secreto NTFY_TOPIC")

    searches = json.loads(
        SEARCH_FILE.read_text(encoding="utf-8")
    )["searches"]

    all_products = {}

    for search in searches:
        products = get_products(search)
        all_products.update(products)

    if not all_products:
        raise RuntimeError("No se han encontrado anuncios")

    if STATE_FILE.exists():
        seen = set(
            json.loads(STATE_FILE.read_text(encoding="utf-8"))
        )
        first_run = False
    else:
        seen = set()
        first_run = True

    if first_run:
        print(
            "Primera ejecución: guardando anuncios existentes "
            "sin enviar notificaciones."
        )
    else:
        new_products = [
            product
            for product_id, product in all_products.items()
            if product_id not in seen
        ]

        print("Anuncios nuevos:", len(new_products))

        for product in new_products:
            send_notification(topic, product)

    updated_seen = seen | set(all_products.keys())

    STATE_FILE.write_text(
        json.dumps(sorted(updated_seen)[-5000:], indent=2),
        encoding="utf-8"
    )


if __name__ == "__main__":
    main()
