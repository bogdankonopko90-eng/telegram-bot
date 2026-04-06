# cart.py
import copy
import threading
import time
import logging
from telebot import types
from config import ADMIN_ID, CURRENCY
from utils import clean_color
from database import db

logger = logging.getLogger(__name__)

# Используем RLock для рекурсивной блокировки (предотвращает deadlock)
cart_cache_lock = threading.RLock()

# Кэш корзин для быстрого доступа
user_carts_cache = {}


def _get_cart_from_db(user_id):
    """Получить корзину из БД"""
    return db.load_cart(user_id)


def _save_cart_to_db(user_id, cart):
    """Сохранить корзину в БД"""
    db.save_cart(user_id, cart)


def format_price(value):
    """Форматирует цену: убирает лишние нули и точку"""
    return f"{value:.4f}".rstrip('0').rstrip('.')


def _get_cart_internal(user_id):
    """Внутренняя функция получения корзины (без блокировки)"""
    if user_id in user_carts_cache:
        return user_carts_cache[user_id]
    cart = _get_cart_from_db(user_id)
    user_carts_cache[user_id] = cart
    return cart


# ========== ПУБЛИЧНЫЕ ФУНКЦИИ ==========
def get_cart(user_id):
    """Получить корзину пользователя (с кэшированием)"""
    with cart_cache_lock:
        return _get_cart_internal(user_id)


def get_cart_for_display(user_id):
    """Получить копию корзины для отображения"""
    cart = get_cart(user_id)
    return copy.deepcopy(cart)


def add_to_cart(user_id, product, quantity=1):
    """Добавить товар в корзину, возвращает новое количество"""
    with cart_cache_lock:
        cart = _get_cart_internal(user_id)
        clean_clr = clean_color(product.get('color', ''))
        item_key = f"{product.get('article', '')}|{clean_clr}"

        if item_key in cart:
            cart[item_key]['quantity'] += quantity
            new_qty = cart[item_key]['quantity']
            logger.debug(f"Добавлено {quantity} к {item_key}, теперь {new_qty}")
        else:
            cart[item_key] = {
                'product': product,
                'quantity': quantity
            }
            new_qty = quantity
            logger.debug(f"Новый товар в корзине: {item_key}, {quantity} шт")

        # Сохраняем в БД
        _save_cart_to_db(user_id, cart)
        return new_qty


def remove_from_cart(user_id, product):
    """Удалить 1 единицу товара из корзины, возвращает новое количество (0 если удален полностью)"""
    with cart_cache_lock:
        cart = _get_cart_internal(user_id)
        clean_clr = clean_color(product.get('color', ''))
        item_key = f"{product.get('article', '')}|{clean_clr}"

        if item_key in cart:
            if cart[item_key]['quantity'] > 1:
                cart[item_key]['quantity'] -= 1
                new_qty = cart[item_key]['quantity']
                logger.debug(f"Удалено 1 из {item_key}, осталось {new_qty}")
            else:
                del cart[item_key]
                new_qty = 0
                logger.debug(f"Товар {item_key} удалён из корзины")

            # Сохраняем в БД
            _save_cart_to_db(user_id, cart)
            return new_qty
        return None


def clear_cart(user_id):
    """Очистить корзину"""
    with cart_cache_lock:
        db.clear_cart(user_id)
        if user_id in user_carts_cache:
            del user_carts_cache[user_id]
        logger.info(f"Корзина пользователя {user_id} очищена")
        return True


def format_cart(cart):
    """Форматирует корзину для отображения"""
    if not cart:
        return None, 0

    response = "🛒 *Ваша корзина:*\n\n"
    total = 0
    item_count = 0

    for item_key, item_data in cart.items():
        item_count += 1
        product = item_data['product']
        quantity = item_data['quantity']

        if product.get('pack', 1) > 1:
            price_per_unit = product.get('pack_price', 0)
            item_total = price_per_unit * quantity
            unit_label = "пач."
            price_display = format_price(price_per_unit) + CURRENCY + "/пач"
        else:
            price_per_unit = product.get('effective_price', 0)
            item_total = price_per_unit * quantity
            unit_label = "шт"
            price_display = format_price(price_per_unit) + CURRENCY

        total += item_total

        response += f"*{item_count}.* 🔖 {product.get('article', '')} — {product.get('color', '')}\n"
        response += f"   📦 {product.get('name', '')}\n"
        response += f"   💰 {price_display} x {quantity} {unit_label} = {format_price(item_total)}{CURRENCY}\n"

        if product.get('pack', 1) > 1:
            response += f"   📦 В пачке: {product.get('pack', 1)} шт\n"

        response += f"   ➖➖➖➖➖➖➖\n"

    response += f"\n💵 *ИТОГО: {format_price(total)}{CURRENCY}*"
    return response, total


def send_order_to_admin(bot, user_id, cart):
    """Отправить заказ администратору и сохранить в БД"""
    if not cart:
        logger.warning(f"Попытка отправить пустой заказ от пользователя {user_id}")
        return

    # Считаем общую сумму
    total = 0
    for item_data in cart.values():
        product = item_data['product']
        quantity = item_data['quantity']
        if product.get('pack', 1) > 1:
            total += product.get('pack_price', 0) * quantity
        else:
            total += product.get('effective_price', 0) * quantity

    # Сохраняем заказ в БД
    order_id = db.save_order(user_id, cart, total)
    logger.info(f"Новый заказ #{order_id} от пользователя {user_id}, {len(cart)} товаров")

    # Формируем информацию о пользователе
    user_info = f"👤 Пользователь ID: {user_id}\n"

    try:
        chat = bot.get_chat(user_id)
        if chat.username:
            user_info += f"📱 Username: @{chat.username}\n"
        if chat.first_name:
            user_info += f"👤 Имя: {chat.first_name}\n"
        if chat.last_name:
            user_info += f"👤 Фамилия: {chat.last_name}\n"
    except Exception as e:
        logger.error(f"Ошибка получения информации о пользователе: {e}")

    order_text = f"📦 НОВЫЙ ЗАКАЗ #{order_id}\n\n{user_info}\n"
    total = 0
    item_count = 0

    for item_data in cart.values():
        item_count += 1
        product = item_data['product']
        quantity = item_data['quantity']

        if product.get('pack', 1) > 1:
            price_per_unit = product.get('pack_price', 0)
            item_total = price_per_unit * quantity
            unit_label = "пач."
            price_display = format_price(price_per_unit) + CURRENCY + "/пач"
        else:
            price_per_unit = product.get('effective_price', 0)
            item_total = price_per_unit * quantity
            unit_label = "шт"
            price_display = format_price(price_per_unit) + CURRENCY

        total += item_total

        order_text += f"{item_count}. 🔖 {product.get('article', '')} — {product.get('color', '')}\n"
        order_text += f"   📦 {product.get('name', '')}\n"
        order_text += f"   💰 {price_display} x {quantity} {unit_label} = {format_price(item_total)}{CURRENCY}\n"

        if product.get('pack', 1) > 1:
            order_text += f"   📦 В пачке: {product.get('pack', 1)} шт\n"

        order_text += f"   ➖➖➖➖➖➖➖\n"

    order_text += f"\n💵 ИТОГО: {format_price(total)}{CURRENCY}"
    order_text += f"\n📅 Дата: {time.strftime('%d.%m.%Y %H:%M:%S')}"

    # Создаем кнопку для связи с пользователем
    markup = None
    try:
        chat = bot.get_chat(user_id)
        if chat.username:
            markup = types.InlineKeyboardMarkup()
            btn_contact = types.InlineKeyboardButton(
                "✉️ Связаться с покупателем",
                url=f"https://t.me/{chat.username}"
            )
            markup.add(btn_contact)
    except Exception as e:
        logger.error(f"Ошибка создания кнопки связи: {e}")

    # Отправляем админу (используем HTML вместо Markdown)
    try:
        bot.send_message(ADMIN_ID, order_text, reply_markup=markup, parse_mode='HTML')
        logger.info(f"Заказ #{order_id} пользователя {user_id} отправлен администратору")
    except Exception as e:
        logger.error(f"Ошибка отправки заказа администратору: {e}")
        try:
            bot.send_message(ADMIN_ID, order_text, reply_markup=markup)
        except:
            logger.error(f"Не удалось отправить заказ администратору")