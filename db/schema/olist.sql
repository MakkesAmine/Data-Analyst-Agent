-- Olist Brazilian E-Commerce (Kaggle, CC BY-NC-SA 4.0): 9 tables, original column names
-- (typos included, e.g. product_name_lenght) so that the data matches its documentation.
-- The loader runs this file inside one transaction, so a reload starts from empty tables.
--
-- Deliberately missing foreign keys, because the source data does not satisfy them:
--   products.product_category_name -> category translation (2 categories have no translation);
--   zip code prefixes -> geolocation (157 customer prefixes have no coordinates).

DROP TABLE IF EXISTS
    order_reviews, order_payments, order_items, orders, products, sellers, customers,
    geolocation, product_category_name_translation
CASCADE;

CREATE TABLE customers (
    customer_id              text PRIMARY KEY,
    customer_unique_id       text NOT NULL,
    customer_zip_code_prefix text NOT NULL,  -- text: about 24,000 prefixes start with 0
    customer_city            text NOT NULL,
    customer_state           char(2) NOT NULL
);

COMMENT ON TABLE customers IS 'Customers of the Olist marketplace (Brazil). One row per customer_id: each order gets its own customer_id, so a person who ordered several times has several rows with the same customer_unique_id.';
COMMENT ON COLUMN customers.customer_id IS 'Key to orders.customer_id. Each order has its own customer_id.';
COMMENT ON COLUMN customers.customer_unique_id IS 'Identifier of the person behind the order: use it to count distinct customers or repeat buyers.';
COMMENT ON COLUMN customers.customer_zip_code_prefix IS 'First five digits of the customer zip code, stored as text to keep leading zeros. Joins to geolocation.geolocation_zip_code_prefix, which has no row for some prefixes.';
COMMENT ON COLUMN customers.customer_city IS 'Customer city name, lower case and without accents (e.g. sao paulo).';
COMMENT ON COLUMN customers.customer_state IS 'Customer state, two-letter Brazilian code (e.g. SP, RJ).';

-- One row per zip code prefix (the source has about a million rows, many per prefix).
CREATE TABLE geolocation (
    geolocation_zip_code_prefix text PRIMARY KEY,
    geolocation_lat             double precision NOT NULL,
    geolocation_lng             double precision NOT NULL,
    geolocation_city            text NOT NULL,
    geolocation_state           char(2) NOT NULL
);

COMMENT ON TABLE geolocation IS 'Approximate location of Brazilian zip code prefixes. Reduced at load time to one row per prefix: the source lists many points per prefix.';
COMMENT ON COLUMN geolocation.geolocation_zip_code_prefix IS 'First five digits of a zip code, stored as text to keep leading zeros. Joins to customers.customer_zip_code_prefix and sellers.seller_zip_code_prefix.';
COMMENT ON COLUMN geolocation.geolocation_lat IS 'Latitude: average of the source points for this prefix.';
COMMENT ON COLUMN geolocation.geolocation_lng IS 'Longitude: average of the source points for this prefix.';
COMMENT ON COLUMN geolocation.geolocation_city IS 'City name for this prefix (the first in alphabetical order when the source lists several spellings).';
COMMENT ON COLUMN geolocation.geolocation_state IS 'State for this prefix, two-letter Brazilian code.';

CREATE TABLE sellers (
    seller_id              text PRIMARY KEY,
    seller_zip_code_prefix text NOT NULL,
    seller_city            text NOT NULL,
    seller_state           char(2) NOT NULL
);

COMMENT ON TABLE sellers IS 'Sellers who fulfilled orders on the Olist marketplace.';
COMMENT ON COLUMN sellers.seller_id IS 'Seller identifier. Key to order_items.seller_id.';
COMMENT ON COLUMN sellers.seller_zip_code_prefix IS 'First five digits of the seller zip code, stored as text to keep leading zeros. Joins to geolocation.geolocation_zip_code_prefix.';
COMMENT ON COLUMN sellers.seller_city IS 'Seller city name, lower case.';
COMMENT ON COLUMN sellers.seller_state IS 'Seller state, two-letter Brazilian code.';

CREATE TABLE product_category_name_translation (
    product_category_name         text PRIMARY KEY,
    product_category_name_english text NOT NULL
);

COMMENT ON TABLE product_category_name_translation IS 'English names of the product categories, which are in Portuguese in products. Two categories used in products have no row here.';
COMMENT ON COLUMN product_category_name_translation.product_category_name IS 'Category name in Portuguese, as in products.product_category_name.';
COMMENT ON COLUMN product_category_name_translation.product_category_name_english IS 'Category name in English (e.g. health_beauty).';

CREATE TABLE products (
    product_id                 text PRIMARY KEY,
    product_category_name      text,
    product_name_lenght        integer,
    product_description_lenght integer,
    product_photos_qty         integer,
    product_weight_g           integer,
    product_length_cm          integer,
    product_height_cm          integer,
    product_width_cm           integer
);

COMMENT ON TABLE products IS 'Products sold on the marketplace. Column names keep the typos of the source (lenght).';
COMMENT ON COLUMN products.product_id IS 'Product identifier. Key to order_items.product_id.';
COMMENT ON COLUMN products.product_category_name IS 'Root category in Portuguese (e.g. beleza_saude). Join product_category_name_translation for the English name. NULL when unknown.';
COMMENT ON COLUMN products.product_name_lenght IS 'Number of characters in the product name.';
COMMENT ON COLUMN products.product_description_lenght IS 'Number of characters in the product description.';
COMMENT ON COLUMN products.product_photos_qty IS 'Number of published product photos.';
COMMENT ON COLUMN products.product_weight_g IS 'Product weight in grams.';
COMMENT ON COLUMN products.product_length_cm IS 'Product length in centimeters.';
COMMENT ON COLUMN products.product_height_cm IS 'Product height in centimeters.';
COMMENT ON COLUMN products.product_width_cm IS 'Product width in centimeters.';

CREATE TABLE orders (
    order_id                      text PRIMARY KEY,
    customer_id                   text NOT NULL REFERENCES customers,
    order_status                  text NOT NULL,
    order_purchase_timestamp      timestamp NOT NULL,
    order_approved_at             timestamp,
    order_delivered_carrier_date  timestamp,
    order_delivered_customer_date timestamp,
    order_estimated_delivery_date timestamp NOT NULL
);

COMMENT ON TABLE orders IS 'Orders placed on the Olist marketplace between 2016 and 2018. One row per order.';
COMMENT ON COLUMN orders.order_id IS 'Order identifier.';
COMMENT ON COLUMN orders.customer_id IS 'Key to customers.customer_id (one customer_id per order).';
COMMENT ON COLUMN orders.order_status IS 'Order status: created, approved, invoiced, processing, shipped, delivered, canceled or unavailable.';
COMMENT ON COLUMN orders.order_purchase_timestamp IS 'When the customer placed the order.';
COMMENT ON COLUMN orders.order_approved_at IS 'When the payment was approved. NULL for some orders.';
COMMENT ON COLUMN orders.order_delivered_carrier_date IS 'When the order was handed to the logistics partner.';
COMMENT ON COLUMN orders.order_delivered_customer_date IS 'When the order was delivered to the customer. NULL when unknown, mostly for orders not delivered.';
COMMENT ON COLUMN orders.order_estimated_delivery_date IS 'Delivery date promised to the customer at purchase time. Compare with order_delivered_customer_date to find late orders.';

CREATE TABLE order_items (
    order_id            text NOT NULL REFERENCES orders,
    order_item_id       integer NOT NULL,
    product_id          text NOT NULL REFERENCES products,
    seller_id           text NOT NULL REFERENCES sellers,
    shipping_limit_date timestamp NOT NULL,
    price               numeric(10, 2) NOT NULL,
    freight_value       numeric(10, 2) NOT NULL,
    PRIMARY KEY (order_id, order_item_id)
);

COMMENT ON TABLE order_items IS 'Items of each order: one row per item. An order with several items has several rows.';
COMMENT ON COLUMN order_items.order_id IS 'Key to orders.order_id.';
COMMENT ON COLUMN order_items.order_item_id IS 'Sequence number of the item within its order (1, 2, ...).';
COMMENT ON COLUMN order_items.product_id IS 'Key to products.product_id.';
COMMENT ON COLUMN order_items.seller_id IS 'Key to sellers.seller_id.';
COMMENT ON COLUMN order_items.shipping_limit_date IS 'Deadline for the seller to hand the item to the logistics partner.';
COMMENT ON COLUMN order_items.price IS 'Item price.';
COMMENT ON COLUMN order_items.freight_value IS 'Freight paid for the item. When an order has several items, the freight is split between them.';

CREATE TABLE order_payments (
    order_id             text NOT NULL REFERENCES orders,
    payment_sequential   integer NOT NULL,
    payment_type         text NOT NULL,
    payment_installments integer NOT NULL,
    payment_value        numeric(10, 2) NOT NULL,
    PRIMARY KEY (order_id, payment_sequential)
);

COMMENT ON TABLE order_payments IS 'Payments of each order. An order paid with several methods has several rows.';
COMMENT ON COLUMN order_payments.order_id IS 'Key to orders.order_id.';
COMMENT ON COLUMN order_payments.payment_sequential IS 'Sequence number of the payment within its order.';
COMMENT ON COLUMN order_payments.payment_type IS 'Payment method: credit_card, boleto, voucher, debit_card or not_defined.';
COMMENT ON COLUMN order_payments.payment_installments IS 'Number of installments chosen by the customer.';
COMMENT ON COLUMN order_payments.payment_value IS 'Amount of this payment.';

-- review_id alone is not unique in the source: a few reviews cover several orders.
CREATE TABLE order_reviews (
    review_id               text NOT NULL,
    order_id                text NOT NULL REFERENCES orders,
    review_score            smallint NOT NULL CHECK (review_score BETWEEN 1 AND 5),
    review_comment_title    text,
    review_comment_message  text,
    review_creation_date    timestamp NOT NULL,
    review_answer_timestamp timestamp NOT NULL,
    PRIMARY KEY (review_id, order_id)
);

COMMENT ON TABLE order_reviews IS 'Satisfaction reviews written by customers. A few reviews cover several orders.';
COMMENT ON COLUMN order_reviews.review_id IS 'Review identifier (not unique alone: see order_id).';
COMMENT ON COLUMN order_reviews.order_id IS 'Key to orders.order_id.';
COMMENT ON COLUMN order_reviews.review_score IS 'Score from 1 (worst) to 5 (best).';
COMMENT ON COLUMN order_reviews.review_comment_title IS 'Title of the comment, in Portuguese. NULL when the customer left none.';
COMMENT ON COLUMN order_reviews.review_comment_message IS 'Comment text, in Portuguese, sometimes on several lines. NULL when the customer left none.';
COMMENT ON COLUMN order_reviews.review_creation_date IS 'When the satisfaction survey was sent to the customer.';
COMMENT ON COLUMN order_reviews.review_answer_timestamp IS 'When the customer answered the survey.';

CREATE INDEX ON orders (customer_id);
CREATE INDEX ON order_items (product_id);
CREATE INDEX ON order_items (seller_id);
CREATE INDEX ON order_reviews (order_id);
