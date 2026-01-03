import pandas as pd
import re
import mysql.connector

DATA_PATH = "data/"

DB_CONFIG = {
    "host": "localhost",
    "user": "root",
    "password": "14912",   
    "database": "fleximart"
}

# Read CSV files
customers_df = pd.read_csv(DATA_PATH + "customers_raw.csv")
products_df = pd.read_csv(DATA_PATH + "products_raw.csv")
sales_df = pd.read_csv(DATA_PATH + "sales_raw.csv")

# ---------------- REMOVE DUPLICATES ----------------

customers_df = customers_df.drop_duplicates()
products_df = products_df.drop_duplicates()
sales_df = sales_df.drop_duplicates()

# ---------------- HANDLE MISSING EMAILS ----------------

def generate_email(row):
    if pd.isna(row["email"]) or row["email"].strip() == "":
        return f"{row['first_name'].lower()}.{row['last_name'].lower()}@unknown.com"
    return row["email"]

customers_df["email"] = customers_df.apply(generate_email, axis=1)

# ---------------- STANDARDIZE PHONE NUMBERS ----------------

def clean_phone(phone):
    if pd.isna(phone):
        return None
    digits = re.sub(r"\D", "", str(phone))
    if len(digits) == 10:
        return "+91-" + digits
    elif len(digits) == 12 and digits.startswith("91"):
        return "+91-" + digits[2:]
    return None

customers_df["phone"] = customers_df["phone"].apply(clean_phone)

# ---------------- STANDARDIZE DATES ----------------

customers_df["registration_date"] = pd.to_datetime(
    customers_df["registration_date"], errors="coerce"
).dt.date

sales_df["transaction_date"] = pd.to_datetime(
    sales_df["transaction_date"], errors="coerce"
).dt.date

# ---------------- PRINT RESULTS ----------------

print("CLEANED CUSTOMERS:")
print(customers_df.head(), "\n")

print("CLEANED PRODUCTS:")
print(products_df.head(), "\n")

print("CLEANED SALES:")
print(sales_df.head())

# ---------------- ID MAPPINGS ----------------

conn = mysql.connector.connect(**DB_CONFIG)
cursor = conn.cursor()

# Map customer_code (C001) → customer_id (INT)
cursor.execute("SELECT customer_id, email FROM customers")
customer_map = {email: cid for cid, email in cursor.fetchall()}

# Map product_id (P001) → product_key (INT)
cursor.execute("SELECT product_id, product_name FROM products")
product_map = {name: pid for pid, name in cursor.fetchall()}

cursor.close()
conn.close()


# ---------------- LOAD INTO MYSQL ----------------



try:
    conn = mysql.connector.connect(**DB_CONFIG)
    cursor = conn.cursor()

    # ---------- LOAD CUSTOMERS ----------
    insert_customer_query = """
    INSERT IGNORE INTO customers
    (first_name, last_name, email, phone, city, registration_date)
    VALUES (%s, %s, %s, %s, %s, %s)
    """

    customers_inserted = 0
    for _, row in customers_df.iterrows():
        cursor.execute(
            insert_customer_query,
            (
                row["first_name"],
                row["last_name"],
                row["email"],
                row["phone"],
                row["city"],
                row["registration_date"]
            )
        )
        customers_inserted += cursor.rowcount

    print(f"✅ {customers_inserted} customers inserted.")

    # ---------- LOAD PRODUCTS ----------
    insert_product_query = """
    INSERT INTO products
    (product_name, category, price, stock_quantity)
    VALUES (%s, %s, %s, %s)
    """

    products_inserted = 0
    for _, row in products_df.iterrows():
        price = row["price"]
        stock = row["stock_quantity"]

        if pd.isna(price):
            price = 0.0
        if pd.isna(stock):
            stock = 0

        cursor.execute(
            insert_product_query,
            (
                row["product_name"],
                row["category"],
                float(price),
                int(stock)
            )
        )
        products_inserted += 1

    print(f"✅ {products_inserted} products inserted.")

    conn.commit()

except Exception as e:
    print("❌ Error during MySQL load:", e)

finally:
    if conn.is_connected():
        cursor.close()
        conn.close()

# ---------------- LOAD ORDERS & ORDER ITEMS ----------------

try:
    conn = mysql.connector.connect(**DB_CONFIG)
    cursor = conn.cursor()

    for _, row in sales_df.iterrows():
        customer_email = customers_df.loc[
            customers_df["customer_id"] == row["customer_id"], "email"
        ].values

        if len(customer_email) == 0:
            continue

        customer_id = customer_map.get(customer_email[0])

        if not customer_id:
            continue

        total_amount = row["quantity"] * row["unit_price"]

        # Insert into orders
        cursor.execute(
            """
            INSERT INTO orders (customer_id, order_date, total_amount, status)
            VALUES (%s, %s, %s, %s)
            """,
            (
                customer_id,
                row["transaction_date"],
                total_amount,
                row["status"]
            )
        )

        order_id = cursor.lastrowid

        # Get product_id
        product_name = products_df.loc[
            products_df["product_id"] == row["product_id"], "product_name"
        ].values

        if len(product_name) == 0:
            continue

        product_id = product_map.get(product_name[0])

        if not product_id:
            continue

        # Insert into order_items
        cursor.execute(
            """
            INSERT INTO order_items
            (order_id, product_id, quantity, unit_price, subtotal)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (
                order_id,
                product_id,
                row["quantity"],
                row["unit_price"],
                total_amount
            )
        )

    conn.commit()
    print("✅ Orders and order_items loaded successfully.")

except Exception as e:
    print("❌ Error loading orders:", e)

finally:
    cursor.close()
    conn.close()
