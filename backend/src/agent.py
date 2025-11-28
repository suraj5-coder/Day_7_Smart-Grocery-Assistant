# food_agent_sqlite.py
"""
Day 7 – Food & Grocery Ordering Voice Agent (SQLite) - Indian Context
- Store Name: The Fresh Basket
- Uses SQLite DB 'order_db.sqlite'
- Features: Catalog, Cart, Ingredients Logic, Order Placement, Cancellation, Tracking
"""

import json
import logging
import os
import sqlite3
import uuid
import asyncio
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional, Annotated

from dotenv import load_dotenv
from pydantic import Field
from livekit.agents import (
    Agent,
    AgentSession,
    JobContext,
    JobProcess,
    RoomInputOptions,
    WorkerOptions,
    cli,
    function_tool,
    RunContext,
)

from livekit.plugins import murf, silero, google, deepgram, noise_cancellation
from livekit.plugins.turn_detector.multilingual import MultilingualModel

# -------------------------
# Logging
# -------------------------
logger = logging.getLogger("food_agent_sqlite")
logger.setLevel(logging.INFO)
handler = logging.StreamHandler()
handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
logger.addHandler(handler)

load_dotenv(".env.local")

# -------------------------
# DB config & seeding
# -------------------------
DB_FILE = "order_db.sqlite"


def get_db_path() -> str:
    try:
        base = os.path.abspath(os.path.dirname(__file__))
    except NameError:
        base = os.getcwd()
    if not os.path.isdir(base):
        os.makedirs(base, exist_ok=True)
    return os.path.join(base, DB_FILE)


def get_conn():
    path = get_db_path()
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def seed_database():
    """Create tables and seed the NEW catalog if empty."""
    try:
        conn = get_conn()
        cur = conn.cursor()

        # Create catalog table
        cur.execute("""
            CREATE TABLE IF NOT EXISTS catalog (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                category TEXT,
                price REAL NOT NULL,
                brand TEXT,
                size TEXT,
                units TEXT,
                tags TEXT -- JSON encoded list
            )
        """)

        # Orders table
        cur.execute("""
            CREATE TABLE IF NOT EXISTS orders (
                order_id TEXT PRIMARY KEY,
                timestamp TEXT,
                total REAL,
                customer_name TEXT,
                address TEXT,
                status TEXT DEFAULT 'received',
                created_at TEXT DEFAULT (datetime('now')),
                updated_at TEXT DEFAULT (datetime('now'))
            )
        """)

        # Order items
        cur.execute("""
            CREATE TABLE IF NOT EXISTS order_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id TEXT,
                item_id TEXT,
                name TEXT,
                unit_price REAL,
                quantity INTEGER,
                notes TEXT,
                FOREIGN KEY(order_id) REFERENCES orders(order_id) ON DELETE CASCADE
            )
        """)

        # Check if catalog empty
        cur.execute("SELECT COUNT(1) FROM catalog")
        if cur.fetchone()[0] == 0:
            catalog = [
                # Dairy
                ("milk-amul-1l", "Amul Taaza Milk", "Dairy", 72.00, "Amul", "1L", "pack", json.dumps(["dairy", "essential", "chai"])),
                ("paneer-200g", "Amul Malai Paneer", "Dairy", 95.00, "Amul", "200g", "pack", json.dumps(["dairy", "protein", "veg"])),
                ("butter-100g", "Amul Butter", "Dairy", 58.00, "Amul", "100g", "pack", json.dumps(["dairy", "sandwich"])),
                ("curd-400g", "Mother Dairy Dahi", "Dairy", 40.00, "Mother Dairy", "400g", "cup", json.dumps(["dairy"])),
                ("eggs-6", "Farm Fresh Eggs", "Dairy", 60.00, "Fresho", "6pcs", "pack", json.dumps(["eggs", "protein", "breakfast"])),

                # Bakery (NEW)
                ("bread-white", "Modern White Bread", "Bakery", 45.00, "Modern", "400g", "pack", json.dumps(["bread", "sandwich", "breakfast"])),
                ("bread-wheat", "Britannia Wheat Bread", "Bakery", 55.00, "Britannia", "400g", "pack", json.dumps(["bread", "sandwich", "healthy"])),

                # Staples/Pantry
                ("atta-5kg", "Aashirvaad Whole Wheat Atta", "Staples", 245.00, "Aashirvaad", "5kg", "bag", json.dumps(["flour", "roti"])),
                ("rice-basmati-1kg", "India Gate Basmati Rice", "Staples", 160.00, "India Gate", "1kg", "bag", json.dumps(["rice", "premium"])),
                ("dal-toor-1kg", "Tata Sampann Toor Dal", "Staples", 185.00, "Tata", "1kg", "pack", json.dumps(["protein", "dal"])),
                ("salt-1kg", "Tata Salt", "Staples", 28.00, "Tata", "1kg", "pack", json.dumps(["essential"])),
                ("sugar-1kg", "Madhur Sugar", "Staples", 60.00, "Madhur", "1kg", "pack", json.dumps(["sweet", "chai"])),
                ("peanut-butter", "Sundrop Peanut Butter", "Staples", 180.00, "Sundrop", "340g", "jar", json.dumps(["sandwich", "protein", "breakfast"])),
                
                # Snacks & Instant & Beverages
                ("maggi-masala", "Maggi 2-Minute Noodles", "Instant Food", 14.00, "Nestle", "70g", "pack", json.dumps(["snack", "noodles"])),
                ("biscuits-marie", "Britannia Marie Gold", "Snacks", 35.00, "Britannia", "250g", "pack", json.dumps(["tea-time"])),
                ("chips-lays", "Lays Magic Masala", "Snacks", 20.00, "Lays", "50g", "pack", json.dumps(["snack", "spicy"])),
                ("chocolate-dairy", "Cadbury Dairy Milk", "Chocolates", 40.00, "Cadbury", "50g", "bar", json.dumps(["sweet", "chocolate", "dessert"])),
                ("coke-750ml", "Coca Cola", "Beverages", 45.00, "Coke", "750ml", "bottle", json.dumps(["drink", "soda"])),
                ("tea-250g", "Red Label Tea", "Beverages", 140.00, "Brooke Bond", "250g", "pack", json.dumps(["chai", "tea"])),
                
                # Veggies & Meat
                ("potato-1kg", "Fresh Potatoes", "Vegetables", 40.00, "", "1kg", "kg", json.dumps(["veg"])),
                ("onion-1kg", "Fresh Onions", "Vegetables", 55.00, "", "1kg", "kg", json.dumps(["veg"])),
                ("tomato-1kg", "Fresh Tomatoes", "Vegetables", 60.00, "", "1kg", "kg", json.dumps(["veg"])),
                ("ginger-100g", "Fresh Ginger", "Vegetables", 20.00, "", "100g", "g", json.dumps(["veg", "chai"])),
                ("chicken-1kg", "Fresh Chicken Curry Cut", "Meat", 220.00, "Fresho", "1kg", "pack", json.dumps(["non-veg", "chicken", "protein"])),
            ]
            cur.executemany("""
                INSERT INTO catalog (id, name, category, price, brand, size, units, tags)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, catalog)
            conn.commit()
            logger.info(f"✅ Seeded Indian catalog into {get_db_path()}")

        conn.close()
    except Exception as e:
        logger.exception("Failed to seed database: %s", e)


# Seed DB on import
seed_database()

# -------------------------
# Cart & Data
# -------------------------
@dataclass
class CartItem:
    item_id: str
    name: str
    unit_price: float
    quantity: int = 1
    notes: str = ""

@dataclass
class Userdata:
    cart: List[CartItem] = field(default_factory=list)
    customer_name: Optional[str] = None

# -------------------------
# DB Logic
# -------------------------

def find_catalog_item_by_id_db(item_id: str) -> Optional[dict]:
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM catalog WHERE LOWER(id) = LOWER(?) LIMIT 1", (item_id,))
    row = cur.fetchone()
    conn.close()
    if not row: return None
    record = dict(row)
    try: record["tags"] = json.loads(record.get("tags") or "[]")
    except: record["tags"] = []
    return record


def search_catalog_by_name_db(query: str) -> List[dict]:
    q = f"%{query.lower()}%"
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        SELECT * FROM catalog
        WHERE LOWER(name) LIKE ? OR LOWER(tags) LIKE ?
        LIMIT 50
    """, (q, q))
    rows = cur.fetchall()
    conn.close()
    results = []
    for r in rows:
        rec = dict(r)
        try: rec["tags"] = json.loads(rec.get("tags") or "[]")
        except: rec["tags"] = []
        results.append(rec)
    return results


def insert_order_db(order_id: str, timestamp: str, total: float, customer_name: str, address: str, status: str, items: List[CartItem]):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO orders (order_id, timestamp, total, customer_name, address, status, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, datetime('now'), datetime('now'))
    """, (order_id, timestamp, total, customer_name, address, status))
    for ci in items:
        cur.execute("""
            INSERT INTO order_items (order_id, item_id, name, unit_price, quantity, notes)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (order_id, ci.item_id, ci.name, ci.unit_price, ci.quantity, ci.notes))
    conn.commit()
    conn.close()


def get_order_db(order_id: str) -> Optional[dict]:
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM orders WHERE order_id = ? LIMIT 1", (order_id,))
    o = cur.fetchone()
    if not o:
        conn.close()
        return None
    order = dict(o)
    cur.execute("SELECT * FROM order_items WHERE order_id = ?", (order_id,))
    items = [dict(r) for r in cur.fetchall()]
    conn.close()
    order["items"] = items
    return order


def list_orders_db(limit: int = 10, customer_name: Optional[str] = None) -> List[dict]:
    conn = get_conn()
    cur = conn.cursor()
    if customer_name:
        cur.execute("SELECT * FROM orders WHERE LOWER(customer_name) = LOWER(?) ORDER BY created_at DESC LIMIT ?", (customer_name, limit))
    else:
        cur.execute("SELECT * FROM orders ORDER BY created_at DESC LIMIT ?", (limit,))
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return rows


def update_order_status_db(order_id: str, new_status: str) -> bool:
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("UPDATE orders SET status = ?, updated_at = datetime('now') WHERE order_id = ?", (new_status, order_id))
    changed = cur.rowcount
    conn.commit()
    conn.close()
    return changed > 0

# -------------------------
# SIMULATION & LOGIC
# -------------------------
RECIPE_MAP = {
    "chai": ["milk-amul-1l", "tea-250g", "sugar-1kg", "ginger-100g"],
    "paneer butter masala": ["paneer-200g", "butter-100g", "tomato-1kg"],
    "maggi": ["maggi-masala"],
    "sandwich": ["bread-white", "butter-100g"],
    "peanut butter sandwich": ["bread-wheat", "peanut-butter"],
}

import re
_NUMBER_WORDS = {'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5}

def _parse_servings_from_text(text: str) -> int:
    text = (text or "").lower()
    m = re.search(r"for\s+(\d+)\s*", text)
    if m:
        try: return max(1, int(m.group(1)))
        except: pass
    for word, num in _NUMBER_WORDS.items():
        if f"for {word}" in text: return num
    return 1

def _infer_items_from_tags(query: str, max_results: int = 6) -> List[str]:
    words = re.findall(r"\w+", (query or "").lower())
    found = []
    conn = get_conn()
    cur = conn.cursor()
    for w in words:
        if len(found) >= max_results: break
        q = f"%\"{w}\"%"
        cur.execute("SELECT * FROM catalog WHERE LOWER(tags) LIKE ? OR LOWER(name) LIKE ? LIMIT 10", (q, f"%{w}%"))
        rows = cur.fetchall()
        for r in rows:
            rid = r["id"]
            if rid not in found:
                found.append(rid)
    conn.close()
    return found

STATUS_FLOW = ["received", "confirmed", "shipped", "out_for_delivery", "delivered"]

async def simulate_delivery_flow(order_id: str):
    await asyncio.sleep(5)
    for next_status in STATUS_FLOW[1:]:
        curr_order = get_order_db(order_id)
        if curr_order and curr_order.get("status") == "cancelled":
            return
        update_order_status_db(order_id, next_status)
        await asyncio.sleep(5)

def cart_total(cart: List[CartItem]) -> float:
    return round(sum(ci.unit_price * ci.quantity for ci in cart), 2)

# -------------------------
# TOOLS
# -------------------------
@function_tool
async def find_item(
    ctx: RunContext[Userdata],
    query: Annotated[str, Field(description="Name or partial name (e.g., 'milk', 'chocolate')")],
) -> str:
    matches = search_catalog_by_name_db(query)
    if not matches:
        return f"No items found matching '{query}'. We have Dairy, Bread, Snacks, Coke, Chicken, etc."
    lines = []
    for it in matches[:10]:
        lines.append(f"- {it['name']} — ₹{it['price']:.2f}")
    return "Found:\n" + "\n".join(lines)


@function_tool
async def add_to_cart(
    ctx: RunContext[Userdata],
    query: Annotated[str, Field(description="Name of item to add (e.g. 'Amul Milk', 'Coke')")],
    quantity: Annotated[int, Field(description="Quantity", default=1)] = 1,
) -> str:
    # Intelligent add: First search, then add the best match
    matches = search_catalog_by_name_db(query)
    if not matches:
        return f"I couldn't find '{query}' in the catalog."
    
    # Pick top match
    item = matches[0]
    item_id = item["id"]

    for ci in ctx.userdata.cart:
        if ci.item_id.lower() == item_id.lower():
            ci.quantity += quantity
            return f"Updated {ci.name} to {ci.quantity} units. Total: ₹{cart_total(ctx.userdata.cart):.2f}"

    ci = CartItem(item_id=item["id"], name=item["name"], unit_price=float(item["price"]), quantity=quantity)
    ctx.userdata.cart.append(ci)
    return f"Added {quantity} x {item['name']} to cart. Total: ₹{cart_total(ctx.userdata.cart):.2f}"


@function_tool
async def remove_from_cart(
    ctx: RunContext[Userdata],
    query: Annotated[str, Field(description="Name of item to remove")],
) -> str:
    # Fuzzy removal
    original_len = len(ctx.userdata.cart)
    # Filter out items where name contains query or query contains name
    ctx.userdata.cart = [ci for ci in ctx.userdata.cart if query.lower() not in ci.name.lower()]
    
    if len(ctx.userdata.cart) == original_len:
        return f"Could not find '{query}' in your cart."
    
    return f"Removed {query} from cart. New Total: ₹{cart_total(ctx.userdata.cart):.2f}"


@function_tool
async def show_cart(ctx: RunContext[Userdata]) -> str:
    if not ctx.userdata.cart:
        return "Your cart is empty."
    lines = [f"{ci.quantity} x {ci.name} (₹{ci.unit_price * ci.quantity:.2f})" for ci in ctx.userdata.cart]
    return "Cart:\n" + "\n".join(lines) + f"\nTotal: ₹{cart_total(ctx.userdata.cart):.2f}"


@function_tool
async def ingredients_for(
    ctx: RunContext[Userdata],
    dish_name: Annotated[str, Field(description="Name of dish e.g. 'Peanut Butter Sandwich', 'Chai'")],
) -> str:
    """Intelligent tool: Adds multiple items needed for a dish."""
    dish = dish_name.lower().strip()
    
    # Check recipe map first
    target_ids = []
    if dish in RECIPE_MAP:
        target_ids = RECIPE_MAP[dish]
    else:
        # Fallback to tags
        target_ids = _infer_items_from_tags(dish)

    if not target_ids:
        return f"I don't have a specific recipe for {dish_name}, but I can search for individual items."

    added_names = []
    for tid in target_ids:
        item = find_catalog_item_by_id_db(tid)
        if item:
            # Add logic
            found = False
            for ci in ctx.userdata.cart:
                if ci.item_id == tid:
                    ci.quantity += 1
                    found = True
            if not found:
                ctx.userdata.cart.append(CartItem(item_id=item['id'], name=item['name'], unit_price=float(item['price'])))
            added_names.append(item['name'])

    return f"Added ingredients for {dish_name}: {', '.join(added_names)}. Cart Total: ₹{cart_total(ctx.userdata.cart):.2f}"


@function_tool
async def place_order(
    ctx: RunContext[Userdata],
    customer_name: Annotated[str, Field(description="Customer Name")],
    address: Annotated[str, Field(description="Delivery Address")],
) -> str:
    if not ctx.userdata.cart:
        return "Cart is empty."

    order_id = str(uuid.uuid4())[:8]
    now = datetime.utcnow().isoformat() + "Z"
    total = cart_total(ctx.userdata.cart)

    insert_order_db(order_id, now, total, customer_name, address, "received", ctx.userdata.cart)
    
    # Clear cart
    ctx.userdata.cart = []
    
    # Start Simulation
    try:
        asyncio.create_task(simulate_delivery_flow(order_id))
    except:
        loop = asyncio.new_event_loop()
        asyncio.get_event_loop().call_soon_threadsafe(lambda: asyncio.create_task(simulate_delivery_flow(order_id)))

    return f"Order placed! ID: {order_id}. Total: ₹{total:.2f}. Status: Received. You can ask me to track it."


@function_tool
async def get_order_status(
    ctx: RunContext[Userdata],
    order_id: Annotated[str, Field(description="Order ID to track")],
) -> str:
    o = get_order_db(order_id)
    if not o: return "Order not found."
    return f"Order {order_id} is currently: {o['status'].upper()}"


class FoodAgent(Agent):
    def __init__(self):
        super().__init__(
            instructions="""
            You are 'Robin', the store manager at 'The Fresh Basket' (New Store).
            Currency: Indian Rupees (₹).
            
            Menu Highlights:
            - Dairy: Amul Milk, Eggs, Butter, Paneer.
            - Bakery: Modern Bread.
            - Snacks: Maggi, Lays, Chocolate (Dairy Milk), Coke.
            - Staples: Atta, Rice, Dal, Peanut Butter.
            - Meat: Chicken.

            Capabilities:
            1. Search & Add items.
            2. "Ingredients for X": Use the `ingredients_for` tool if user asks for a dish (e.g. "I want to make a sandwich").
            3. Place Order: Ask for Name & Address.
            4. Track Order: Check status (Simulated).

            Be concise and helpful. 
            """,
            tools=[find_item, add_to_cart, remove_from_cart, show_cart, ingredients_for, place_order, get_order_status],
        )

def prewarm(proc: JobProcess):
    try: proc.userdata["vad"] = silero.VAD.load()
    except: pass

async def entrypoint(ctx: JobContext):
    ctx.log_context_fields = {"room": ctx.room.name}
    logger.info("🚀 STARTING THE FRESH BASKET AGENT")

    userdata = Userdata()
    session = AgentSession(
        stt=deepgram.STT(model="nova-3"),
        llm=google.LLM(model="gemini-2.5-flash"),
        tts=murf.TTS(
            voice="en-US-marcus",
            style="Conversational",
            text_pacing=True,
        ),
        turn_detection=MultilingualModel(),
        vad=ctx.proc.userdata.get("vad"),
        userdata=userdata,
    )

    await session.start(
        agent=FoodAgent(),
        room=ctx.room,
        room_input_options=RoomInputOptions(noise_cancellation=noise_cancellation.BVC()),
    )
    await ctx.connect()

if __name__ == "__main__":
    cli.run_app(WorkerOptions(entrypoint_fnc=entrypoint, prewarm_fnc=prewarm))