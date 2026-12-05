"""A tiny synthetic copy of the Olist dataset, shared by the loader and MCP server tests.

The rows are invented for the tests: they only mimic the shape of the Kaggle files.
"""

import csv

from loaders import olist

MULTILINE_COMMENT = 'Chegou rápido!\nRecomendo, "ótimo" vendedor.\nObrigada, São Paulo.'
# Longer than the 100 characters sample_values keeps.
LONG_COMMENT = (
    "Pedido cancelado sem nenhum aviso. Esperei duas semanas, ninguém respondeu às mensagens"
    " e o reembolso ainda não apareceu na minha conta."
)

MINI_OLIST = {
    "customers": [
        [
            "customer_id",
            "customer_unique_id",
            "customer_zip_code_prefix",
            "customer_city",
            "customer_state",
        ],
        ["c1", "u1", "01037", "sao paulo", "SP"],
        ["c2", "u2", "22041", "rio de janeiro", "RJ"],
        ["c3", "u1", "01037", "sao paulo", "SP"],
    ],
    "geolocation": [
        [
            "geolocation_zip_code_prefix",
            "geolocation_lat",
            "geolocation_lng",
            "geolocation_city",
            "geolocation_state",
        ],
        ["01037", "-23.5", "-46.6", "são paulo", "SP"],
        ["01037", "-23.7", "-46.8", "sao paulo", "SP"],
        ["22041", "-22.9", "-43.2", "rio de janeiro", "RJ"],
    ],
    "sellers": [
        ["seller_id", "seller_zip_code_prefix", "seller_city", "seller_state"],
        ["s1", "13023", "campinas", "SP"],
        ["s2", "22041", "rio de janeiro", "RJ"],
    ],
    "product_category_name_translation": [
        ["product_category_name", "product_category_name_english"],
        ["beleza_saude", "health_beauty"],
        ["informatica_acessorios", "computers_accessories"],
    ],
    "products": [
        [
            "product_id",
            "product_category_name",
            "product_name_lenght",
            "product_description_lenght",
            "product_photos_qty",
            "product_weight_g",
            "product_length_cm",
            "product_height_cm",
            "product_width_cm",
        ],
        ["p1", "beleza_saude", "40", "287", "1", "225", "16", "10", "14"],
        ["p2", "informatica_acessorios", "52", "1100", "3", "700", "30", "8", "20"],
        ["p3", "", "", "", "", "300", "20", "5", "15"],
    ],
    "orders": [
        [
            "order_id",
            "customer_id",
            "order_status",
            "order_purchase_timestamp",
            "order_approved_at",
            "order_delivered_carrier_date",
            "order_delivered_customer_date",
            "order_estimated_delivery_date",
        ],
        [
            "o1",
            "c1",
            "delivered",
            "2017-10-02 10:56:33",
            "2017-10-02 11:07:15",
            "2017-10-04 19:55:00",
            "2017-10-10 21:25:13",
            "2017-10-18 00:00:00",
        ],
        [
            "o2",
            "c2",
            "delivered",
            "2018-01-10 09:00:00",
            "2018-01-10 09:30:00",
            "2018-01-12 15:00:00",
            "2018-01-20 18:00:00",
            "2018-01-25 00:00:00",
        ],
        ["o3", "c3", "canceled", "2018-03-01 12:00:00", "", "", "", "2018-03-20 00:00:00"],
    ],
    "order_items": [
        [
            "order_id",
            "order_item_id",
            "product_id",
            "seller_id",
            "shipping_limit_date",
            "price",
            "freight_value",
        ],
        ["o1", "1", "p1", "s1", "2017-10-06 11:07:15", "29.99", "8.72"],
        ["o2", "1", "p2", "s2", "2018-01-15 09:30:00", "120.00", "15.10"],
        ["o2", "2", "p3", "s2", "2018-01-15 09:30:00", "35.50", "15.10"],
    ],
    "order_payments": [
        ["order_id", "payment_sequential", "payment_type", "payment_installments", "payment_value"],
        ["o1", "1", "credit_card", "1", "38.71"],
        ["o2", "1", "boleto", "1", "100.00"],
        ["o2", "2", "voucher", "1", "85.80"],
    ],
    # r1 covers two orders, as a few reviews do in the real data.
    "order_reviews": [
        [
            "review_id",
            "order_id",
            "review_score",
            "review_comment_title",
            "review_comment_message",
            "review_creation_date",
            "review_answer_timestamp",
        ],
        ["r1", "o1", "5", "Ótimo", MULTILINE_COMMENT, "2017-10-11 00:00:00", "2017-10-12 10:00:00"],
        ["r1", "o2", "5", "", "", "2018-01-21 00:00:00", "2018-01-22 08:00:00"],
        ["r2", "o3", "1", "", LONG_COMMENT, "2018-03-21 00:00:00", "2018-03-21 09:00:00"],
    ],
}


def write_mini_olist(folder):
    folder.mkdir(parents=True, exist_ok=True)
    for table, rows in MINI_OLIST.items():
        # One file starts with a byte-order mark, as some Kaggle exports do.
        encoding = "utf-8-sig" if table == "product_category_name_translation" else "utf-8"
        path = folder / olist.CSV_FILES[table]
        with path.open("w", encoding=encoding, newline="") as f:
            csv.writer(f, lineterminator="\n").writerows(rows)
    return folder
