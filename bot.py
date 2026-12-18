
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import urljoin, quote

import requests
from bs4 import BeautifulSoup

BASE_URL = "https://www.vinted.es"
SEARCH_FILE = Path("searches.json")
STATE_FILE = Path("seen.json")
STATUS_FILE = Path("status.json")

FAILURE_LIMIT = 3
BLOCK_WAIT = 0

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

    if not products:
        raise RuntimeError("No se han encontrado anuncios")

    return products


def notify(topic, title, message, click=None):
    headers = {
        "Title": title,
        "Priority": "high"
    }

    if click:
        headers["Click"] = click

    response = requests.post(
        "https://ntfy.sh/" + quote(topic, safe=""),
        data=message.encode("utf-8"),
        headers=headers,
        timeout=20
    )

    response.raise_for_status()


def send_notification(topic, product):
    message = (
        f'{product["title"]}\n'
        f'Precio: {product["price"]}\n'
        f'Búsqueda: {product["search"]}'
    )

    notify(
        topic,
        "Nuevo anuncio de 5SOS en Vinted",
        message,
        product["url"]
    )

    print("Notificación enviada:", product["id"])


def load_status():
    if STATUS_FILE.exists():
        return json.loads(
            STATUS_FILE.read_text(encoding="utf-8")
        )

    return {
        "failures": 0,
        "alert_sent": False,
        "blocked_until": 0
    }


def save_status(status):
    STATUS_FILE.write_text(
        json.dumps(status, indent=2),
        encoding="utf-8"
    )


def save_seen(seen):
    STATE_FILE.write_text(
        json.dumps(sorted(seen), indent=2),
        encoding="utf-8"
    )


def main():
    topic = os.environ.get("NTFY_TOPIC")

    if not topic:
        raise RuntimeError("Falta el secreto NTFY_TOPIC")

    status = load_status()

    searches = json.loads(
        SEARCH_FILE.read_text(encoding="utf-8")
    )["searches"]

    all_products = {}
    errors = []

    for search in searches:
        try:
            products = get_products(search)
            all_products.update(products)

        except requests.exceptions.HTTPError as error:
            code = error.response.status_code

            print(f'Error {code}: {search["name"]}')
            errors.append(f'Error HTTP {code}')

            if code in (403, 429):
                status["blocked_until"] = (
                    time.time() + BLOCK_WAIT
                )
                print("Consultas pausadas durante una hora.")
                break

        except (requests.exceptions.RequestException,
                RuntimeError) as error:
            print(f'Error: {error}')
            errors.append(str(error))

    if errors:
        status["failures"] += 1

        if (
            status["failures"] >= FAILURE_LIMIT
            and not status["alert_sent"]
        ):
            try:
                notify(
                    topic,
                    "Aviso: bot de Vinted",
                    "El bot lleva varias consultas fallidas. "
                    "Puede haber un bloqueo temporal de Vinted."
                )
                status["alert_sent"] = True

            except requests.exceptions.RequestException:
                print("No se pudo enviar el aviso de error.")

    else:
        if status["alert_sent"]:
            try:
                notify(
                    topic,
                    "Bot de Vinted recuperado",
                    "El bot vuelve a funcionar correctamente."
                )
                status["alert_sent"] = False

            except requests.exceptions.RequestException:
                print("No se pudo enviar el aviso de recuperación.")

        status["failures"] = 0
        status["blocked_until"] = 0

    save_status(status)

        if errors:
        notify(
            topic,
            "Vinted: error de comprobacion",
            "Errores: " + ", ".join(errors)
        )
    else:
        notify(
            topic,
            "Vinted: comprobacion correcta",
            f"Busqueda completada. "
            f"{len(all_products)} anuncios encontrados."
        )

    if not all_products:
        print("Sin resultados válidos. Historial conservado.")
        return

    if STATE_FILE.exists():
        seen = set(
            json.loads(
                STATE_FILE.read_text(encoding="utf-8")
            )
        )
        first_run = False
    else:
        seen = set()
        first_run = True

    if first_run:
        if errors:
            print("Esperando una primera consulta completa.")
            return

        print("Guardando anuncios existentes.")
        seen.update(all_products.keys())

    else:
        new_products = [
            product
            for product_id, product in all_products.items()
            if product_id not in seen
        ]

        print("Anuncios nuevos:", len(new_products))

        for product in new_products:
            try:
                send_notification(topic, product)
                seen.add(product["id"])

            except requests.exceptions.RequestException:
                print("Error enviando notificación.")

    save_seen(seen)


if __name__ == "__main__":
    main()

