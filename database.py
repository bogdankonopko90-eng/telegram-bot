# database.py
import sqlite3
import json
import threading
import time
import logging

logger = logging.getLogger(__name__)

# Блокировка для потокобезопасного доступа к БД
db_lock = threading.RLock()


class CartDatabase:
    def __init__(self, db_path="bot_data.db"):
        self.db_path = db_path
        self._init_db()

    def _connect(self):
        """Создает соединение с БД с поддержкой многопоточности"""
        return sqlite3.connect(self.db_path, check_same_thread=False)

    def _init_db(self):
        """Инициализация базы данных"""
        with db_lock:
            conn = self._connect()
            cursor = conn.cursor()

            # Таблица для корзин
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS carts (
                    user_id INTEGER PRIMARY KEY,
                    cart_data TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')

            # Таблица для заказов
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS orders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    order_data TEXT NOT NULL,
                    total REAL NOT NULL,
                    status TEXT DEFAULT 'new',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')

            # Индекс для быстрого поиска
            cursor.execute('''
                CREATE INDEX IF NOT EXISTS idx_orders_user_id ON orders(user_id)
            ''')
            cursor.execute('''
                CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status)
            ''')

            conn.commit()
            conn.close()
            logger.info("База данных инициализирована")

    def save_cart(self, user_id, cart):
        """Сохранить корзину в БД"""
        with db_lock:
            conn = self._connect()
            cursor = conn.cursor()

            cart_json = json.dumps(cart, ensure_ascii=False, default=str)

            cursor.execute('''
                INSERT OR REPLACE INTO carts (user_id, cart_data, updated_at)
                VALUES (?, ?, CURRENT_TIMESTAMP)
            ''', (user_id, cart_json))

            conn.commit()
            conn.close()
            logger.debug(f"Корзина пользователя {user_id} сохранена")

    def load_cart(self, user_id):
        """Загрузить корзину из БД"""
        with db_lock:
            conn = self._connect()
            cursor = conn.cursor()

            cursor.execute('SELECT cart_data FROM carts WHERE user_id = ?', (user_id,))
            row = cursor.fetchone()

            conn.close()

            if row:
                return json.loads(row[0])
            return {}

    def clear_cart(self, user_id):
        """Очистить корзину в БД"""
        with db_lock:
            conn = self._connect()
            cursor = conn.cursor()

            cursor.execute('DELETE FROM carts WHERE user_id = ?', (user_id,))

            conn.commit()
            conn.close()
            logger.debug(f"Корзина пользователя {user_id} очищена")

    def delete_old_carts(self, days=7):
        """Удалить старые корзины (старше N дней)"""
        with db_lock:
            conn = self._connect()
            cursor = conn.cursor()

            cursor.execute('''
                DELETE FROM carts 
                WHERE updated_at < datetime('now', '-' || ? || ' days')
            ''', (days,))

            deleted = cursor.rowcount
            conn.commit()
            conn.close()

            if deleted:
                logger.info(f"Удалено {deleted} старых корзин")

    def save_order(self, user_id, cart, total):
        """Сохранить заказ в БД"""
        with db_lock:
            conn = self._connect()
            cursor = conn.cursor()

            order_json = json.dumps(cart, ensure_ascii=False, default=str)

            cursor.execute('''
                INSERT INTO orders (user_id, order_data, total)
                VALUES (?, ?, ?)
            ''', (user_id, order_json, total))

            order_id = cursor.lastrowid
            conn.commit()
            conn.close()

            logger.info(f"Заказ #{order_id} пользователя {user_id} сохранен")
            return order_id

    def get_orders(self, user_id=None, limit=50):
        """Получить заказы пользователя"""
        with db_lock:
            conn = self._connect()
            cursor = conn.cursor()

            if user_id:
                cursor.execute('''
                    SELECT id, order_data, total, status, created_at 
                    FROM orders 
                    WHERE user_id = ? 
                    ORDER BY created_at DESC 
                    LIMIT ?
                ''', (user_id, limit))
            else:
                cursor.execute('''
                    SELECT id, user_id, order_data, total, status, created_at 
                    FROM orders 
                    ORDER BY created_at DESC 
                    LIMIT ?
                ''', (limit,))

            rows = cursor.fetchall()
            conn.close()
            return rows


# Создаем глобальный экземпляр БД
db = CartDatabase()


def cleanup_old_carts():
    """Фоновая очистка старых корзин"""
    while True:
        time.sleep(3600)  # Раз в час
        db.delete_old_carts(days=7)
        logger.info("Выполнена очистка старых корзин")