# utils.py
import urllib.parse
import re
import logging
from telebot import types
from config import CURRENCY

logger = logging.getLogger(__name__)

# Список эмодзи для очистки цвета
COLOR_EMOJIS = ['🔴', '🔵', '⚫', '🟢', '🟡', '⚪', '🎨']


def normalize_text(text):
    if not text:
        return ""
    return (text.lower()
            .replace('a', 'а')
            .replace('c', 'с')
            .replace('e', 'е')
            .replace('o', 'о')
            .replace('p', 'р')
            .replace('x', 'х')
            .replace('y', 'у')
            .replace('k', 'к')
            .replace('m', 'м')
            .replace('t', 'т')
            .replace('ё', 'е'))


def clean_color(color):
    """Удаляет эмодзи из строки цвета"""
    for emoji in COLOR_EMOJIS:
        color = color.replace(emoji, '')
    return color.strip()


def escape_markdown(text):
    """Экранирует специальные символы Markdown для Telegram"""
    if not text:
        return text
    escape_chars = r'_*[]()~`>#+-=|{}.!'
    result = ''
    for char in text:
        if char in escape_chars:
            result += '\\' + char
        else:
            result += char
    return result


def encode_callback_data(article, color):
    """
    Кодирует артикул и цвет для безопасной передачи в callback_data
    """
    # Заменяем пробелы на подчеркивания, убираем проблемные символы
    article_encoded = re.sub(r'[^a-zA-Z0-9_а-яА-Я]', '', article.replace(' ', '_').replace('-', '_'))[:15]
    color_encoded = re.sub(r'[^a-zA-Z0-9_а-яА-Я]', '', color.replace(' ', '_'))[:10]

    # Если пусто, используем хэш
    if not article_encoded:
        article_encoded = str(abs(hash(article)))[:12]
    if not color_encoded:
        color_encoded = str(abs(hash(color)))[:8]

    return article_encoded, color_encoded


def decode_callback_data(article_encoded, color_encoded):
    """
    Декодирует артикул и цвет из callback_data
    """
    # Восстанавливаем пробелы
    article = article_encoded.replace('_', ' ')
    color = color_encoded.replace('_', ' ')
    return article, color


def get_current_quantity_from_buttons(message):
    """Извлекает текущее количество из кнопок сообщения"""
    try:
        if message.reply_markup and hasattr(message.reply_markup, 'inline_keyboard'):
            for row in message.reply_markup.inline_keyboard:
                for btn in row:
                    # Новый формат: n|quantity
                    if btn.callback_data and btn.callback_data.startswith('n|'):
                        parts = btn.callback_data.split('|')
                        if len(parts) >= 2:
                            return int(parts[1])
                    # Старый формат для совместимости
                    if btn.callback_data == "noop" and "🛒" in btn.text:
                        parts = btn.text.split()
                        if len(parts) >= 2:
                            return int(parts[1])
    except Exception as e:
        logger.debug(f"Ошибка при получении количества: {e}")
    return 1


def format_product_message(product, show_pack_price=True):
    """Форматирует сообщение с информацией о товаре"""
    response = f"✏️ {product.get('name', '')}\n"
    response += f"🔖 {product.get('article', '')} — {product.get('color', '')}\n"

    price_str = f"{product.get('price', 0):.4f}".rstrip('0').rstrip('.')

    if product.get('sale_price', 0) > 0:
        effective_str = f"{product.get('effective_price', 0):.4f}".rstrip('0').rstrip('.')
        response += f"💰 ~~{price_str}{CURRENCY}~~ ➜ {effective_str}{CURRENCY}"
    else:
        response += f"💰 {price_str}{CURRENCY}"

    if product.get('pack', 1) > 1:
        pack_price_str = f"{product.get('pack_price', 0):.4f}".rstrip('0').rstrip('.')
        response += f" | 📦 {product.get('pack', 1)} шт, пачка {pack_price_str}{CURRENCY}"

    if product.get('stock', 0) > 0:
        response += f"\n📊 {product.get('stock', 0)} шт"
    else:
        response += f"\n❌ Нет в наличии"

    return response


def format_detailed_product_message(product):
    """Детальный формат для точного поиска (с Markdown)"""
    name = escape_markdown(product.get('name', ''))
    article = escape_markdown(product.get('article', ''))

    response = f"📦 *{name}*\n"
    response += f"🔖 Артикул: {article} — {product.get('color', '')}\n"

    price_str = f"{product.get('price', 0):.4f}".rstrip('0').rstrip('.')

    if product.get('sale_price', 0) > 0:
        effective_str = f"{product.get('effective_price', 0):.4f}".rstrip('0').rstrip('.')
        response += f"💰 Цена: ~~{price_str}{CURRENCY}~~ ➜ *{effective_str}{CURRENCY}*\n"
    else:
        response += f"💰 Цена: {price_str}{CURRENCY}\n"

    if product.get('pack', 1) > 1:
        pack_price_str = f"{product.get('pack_price', 0):.4f}".rstrip('0').rstrip('.')
        response += f"📦 В пачке: {product.get('pack', 1)} шт\n"
        response += f"📦 Цена пачки: {pack_price_str}{CURRENCY}\n"

    if product.get('stock', 0) > 0:
        response += f"✅ В наличии: {product.get('stock', 0)} шт"
    else:
        response += f"❌ Нет в наличии"

    return response


def create_cart_buttons(product, current_qty=1, show_photo=False):
    """
    Создает inline кнопки для управления количеством товара
    Все кнопки используют короткие форматы для экономии места
    """
    markup = types.InlineKeyboardMarkup(row_width=3)

    if product.get('pack', 1) > 1:
        qty_label = f"🛒 {current_qty} пач"
    else:
        qty_label = f"🛒 {current_qty} шт"

    # Очищаем цвет от эмодзи
    clean_clr = clean_color(product.get('color', ''))

    # Получаем артикул
    article = product.get('article', '')

    # Кодируем для безопасной передачи
    article_short, color_short = encode_callback_data(article, clean_clr)

    # Используем короткие префиксы: a=add, r=remove, p=photo, n=noop
    btn_minus = types.InlineKeyboardButton(
        "➖",
        callback_data=f"r|{article_short}|{color_short}"
    )
    btn_plus = types.InlineKeyboardButton(
        "➕",
        callback_data=f"a|{article_short}|{color_short}|1"
    )
    btn_show = types.InlineKeyboardButton(
        qty_label,
        callback_data=f"n|{current_qty}"
    )
    markup.add(btn_minus, btn_show, btn_plus)

    if show_photo and product.get('photo'):
        btn_photo = types.InlineKeyboardButton(
            "🖼️ Фото",
            callback_data=f"p|{article_short}|{color_short}"
        )
        markup.add(btn_photo)

    return markup


def create_category_keyboard(categories):
    """Создает клавиатуру с категориями"""
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    buttons = []
    for category in categories:
        if "ручк" in category.lower():
            emoji = "✏️"
        elif "маркер" in category.lower():
            emoji = "🖍️"
        elif "блокнот" in category.lower():
            emoji = "📓"
        elif "канцеляр" in category.lower():
            emoji = "📎"
        elif "бумаг" in category.lower():
            emoji = "📄"
        elif "клей" in category.lower():
            emoji = "🩹"
        elif "калькулятор" in category.lower():
            emoji = "🧮"
        elif "ценник" in category.lower():
            emoji = "🏷️"
        elif "биндер" in category.lower():
            emoji = "📁"
        elif "скрепки" in category.lower():
            emoji = "📌"
        else:
            emoji = "📦"
        buttons.append(types.KeyboardButton(f"{emoji} {category}"))

    for i in range(0, len(buttons), 2):
        if i + 1 < len(buttons):
            markup.add(buttons[i], buttons[i + 1])
        else:
            markup.add(buttons[i])

    markup.add(types.KeyboardButton("🔙 В меню"))
    return markup


def create_subcategory_keyboard(subcategories):
    """Создает клавиатуру с подкатегориями"""
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    buttons = [types.KeyboardButton(f"📁 {sub}") for sub in subcategories]

    for i in range(0, len(buttons), 2):
        if i + 1 < len(buttons):
            markup.add(buttons[i], buttons[i + 1])
        else:
            markup.add(buttons[i])

    markup.add(types.KeyboardButton("🔙 Назад"))
    return markup


def get_main_menu():
    """Возвращает главное меню"""
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    btn_catalog = types.KeyboardButton("📦 Каталог")
    btn_search = types.KeyboardButton("🔍 Поиск")
    btn_cart = types.KeyboardButton("🛒 Корзина")
    btn_popular = types.KeyboardButton("⭐ Популярное")
    btn_shop = types.KeyboardButton("🛍 Web Каталог")
    btn_support = types.KeyboardButton("📞 Связаться с оператором")
    markup.add(btn_catalog, btn_search)
    markup.add(btn_cart, btn_popular)
    markup.add(btn_shop, btn_support)
    return markup


def parse_callback_data(data):
    """
    Парсит callback_data в action и payload
    Поддерживает короткие коды: a=add, r=remove, p=photo, n=noop
    """
    logger.debug(f"Parsing callback_data: {data}")

    # Проверяем на команды корзины
    if data == "cart_order":
        return "cart", "order"
    elif data == "cart_clear":
        return "cart", "clear"

    # Проверяем на команды "Показать ещё"
    if data == "more_results":
        return "more_results", None
    elif data == "more_catalog":
        return "more_catalog", None

    # Проверяем наличие разделителя
    if '|' in data:
        parts = data.split('|')
        action_code = parts[0]

        # Преобразуем короткие коды
        action_map = {
            'a': 'add',
            'r': 'remove',
            'p': 'photo',
            'n': 'noop',
            'c': 'cart'
        }

        action = action_map.get(action_code, action_code)
        payload = '|'.join(parts[1:]) if len(parts) > 1 else ''

        if action in ['add', 'remove', 'photo', 'noop', 'cart']:
            return action, payload

    logger.warning(f"Unknown callback_data format: {data}")
    return data, None