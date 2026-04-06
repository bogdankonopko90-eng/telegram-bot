# bot.py
import telebot
import threading
import copy
import time
import sys
import io
import logging
import json
from telebot import types
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo

from config import TOKEN, ADMIN_ID, CACHE_TTL, IS_LOCAL, CURRENCY
from sheets import (
    get_cached_products, refresh_all_caches,
    background_cache_updater, refresh_raw_cache,
    find_product_by_article_color, get_categories_list,
    get_subcategories, get_products_by_category,
    find_products_by_article, debug_category_products,
    get_category_statistics
)
from search import find_product
from cart import (
    get_cart, add_to_cart, remove_from_cart, clear_cart,
    get_cart_for_display, format_cart, send_order_to_admin
)
from database import cleanup_old_carts
from utils import (
    create_cart_buttons, format_product_message, clean_color,
    create_category_keyboard, create_subcategory_keyboard,
    get_current_quantity_from_buttons, format_detailed_product_message,
    get_main_menu, parse_callback_data, escape_markdown,
    decode_callback_data
)

# ========== НАСТРОЙКА ЛОГИРОВАНИЯ ==========
if sys.platform == 'win32':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8')

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('bot.log', encoding='utf-8'),
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger(__name__)

# ========== ЗАПУСК ==========
bot = telebot.TeleBot(TOKEN)

threading.Thread(target=background_cache_updater, daemon=True).start()
refresh_raw_cache()
get_cached_products()

# ========== ХРАНИЛИЩА С TTL ==========
user_navigation = {}
nav_lock = threading.Lock()
NAV_TTL = 600
MAX_USERS = 1000

user_search_results = {}
search_lock = threading.Lock()
SEARCH_TTL = 1800

user_catalog_state = {}
catalog_lock = threading.Lock()
CATALOG_TTL = 1800


def cleanup_old_search_results():
    while True:
        time.sleep(300)
        current_time = time.time()
        with search_lock:
            to_delete = []
            for user_id, data in user_search_results.items():
                if current_time - data.get('timestamp', 0) > SEARCH_TTL:
                    to_delete.append(user_id)
            for user_id in to_delete:
                del user_search_results[user_id]

            if len(user_search_results) > MAX_USERS:
                sorted_items = sorted(user_search_results.items(), key=lambda x: x[1].get('timestamp', 0))
                for user_id, _ in sorted_items[:len(user_search_results) - MAX_USERS]:
                    del user_search_results[user_id]

            if to_delete:
                logger.info(f"Очищено {len(to_delete)} старых результатов поиска")


def cleanup_old_navigation():
    while True:
        time.sleep(600)
        current_time = time.time()
        with nav_lock:
            to_delete = []
            for user_id, data in user_navigation.items():
                if current_time - data.get('timestamp', 0) > NAV_TTL:
                    to_delete.append(user_id)
            for user_id in to_delete:
                del user_navigation[user_id]

            if len(user_navigation) > MAX_USERS:
                sorted_items = sorted(user_navigation.items(), key=lambda x: x[1].get('timestamp', 0))
                for user_id, _ in sorted_items[:len(user_navigation) - MAX_USERS]:
                    del user_navigation[user_id]

            if to_delete:
                logger.info(f"Очищено {len(to_delete)} старых навигаций")


def cleanup_old_catalog_state():
    while True:
        time.sleep(300)
        current_time = time.time()
        with catalog_lock:
            to_delete = []
            for user_id, data in user_catalog_state.items():
                if current_time - data.get('timestamp', 0) > CATALOG_TTL:
                    to_delete.append(user_id)
            for user_id in to_delete:
                del user_catalog_state[user_id]

            if len(user_catalog_state) > MAX_USERS:
                sorted_items = sorted(user_catalog_state.items(), key=lambda x: x[1].get('timestamp', 0))
                for user_id, _ in sorted_items[:len(user_catalog_state) - MAX_USERS]:
                    del user_catalog_state[user_id]

            if to_delete:
                logger.info(f"Очищено {len(to_delete)} старых состояний каталога")


threading.Thread(target=cleanup_old_search_results, daemon=True).start()
threading.Thread(target=cleanup_old_navigation, daemon=True).start()
threading.Thread(target=cleanup_old_catalog_state, daemon=True).start()
threading.Thread(target=cleanup_old_carts, daemon=True).start()

callback_handlers = {
    "add": lambda call, payload: handle_add_callback(call, payload),
    "remove": lambda call, payload: handle_remove_callback(call, payload),
    "photo": lambda call, payload: handle_photo_callback(call, payload),
    "cart": lambda call, payload: handle_cart_callback(call, payload),
}


# ========== ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ==========
def is_cart_message(message):
    if not message.reply_markup:
        return False
    try:
        if not hasattr(message.reply_markup, 'inline_keyboard'):
            return False
        for row in message.reply_markup.inline_keyboard:
            for btn in row:
                if btn.callback_data and btn.callback_data.startswith('cart_'):
                    return True
    except Exception as e:
        logger.error(f"Ошибка при проверке типа клавиатуры: {e}")
    return False


def safe_edit_message_text(chat_id, message_id, text, parse_mode=None, reply_markup=None):
    try:
        bot.edit_message_text(
            chat_id=chat_id,
            message_id=message_id,
            text=text,
            parse_mode=parse_mode,
            reply_markup=reply_markup
        )
    except Exception as e:
        if "message is not modified" not in str(e):
            logger.error(f"Ошибка при обновлении сообщения: {e}")


def safe_edit_reply_markup(chat_id, message_id, reply_markup=None):
    try:
        bot.edit_message_reply_markup(
            chat_id=chat_id,
            message_id=message_id,
            reply_markup=reply_markup
        )
    except Exception as e:
        if "message is not modified" not in str(e):
            logger.error(f"Ошибка при обновлении клавиатуры: {e}")


def format_price_notification(product, quantity, show_total=True):
    """Форматирует уведомление о добавлении/удалении товара"""
    try:
        if product['pack'] > 1:
            price = product['pack_price']
            unit = "пач"
        else:
            price = product['effective_price']
            unit = "шт"

        total_price = price * quantity
        total_str = f"{total_price:.4f}".rstrip('0').rstrip('.')

        if show_total:
            return f"✅ {product['article']} — {product['color']}\n📦 {quantity} {unit} = {total_str}{CURRENCY}"
        else:
            return f"✅ В корзине: {product['article']} x{quantity} {unit} = {total_str}{CURRENCY}"
    except Exception as e:
        logger.error(f"Ошибка форматирования цены: {e}")
        return f"✅ {product['article']} x{quantity}"


def get_products_for_webapp(category, search, offset, limit):
    """Получить товары для WebApp"""
    all_products = get_cached_products()
    filtered = []

    for p in all_products:
        if category != 'all' and p.get('category') != category:
            continue
        if search:
            search_lower = search.lower()
            if search_lower not in p.get('article', '').lower() and search_lower not in p.get('name', '').lower():
                continue
        filtered.append(p)

    paginated = filtered[offset:offset + limit]

    result = []
    for p in paginated:
        result.append({
            'article': p.get('article'),
            'name': p.get('name'),
            'color': p.get('color'),
            'price': p.get('price'),
            'effective_price': p.get('effective_price'),
            'stock': p.get('stock'),
            'photo': p.get('photo', ''),
            'pack': p.get('pack', 1)
        })

    return result


# ========== КОМАНДЫ ==========
@bot.message_handler(commands=['start'])
def send_welcome(message):
    welcome_text = f"""
👋 *Добро пожаловать в каталог UNIT!*

Здесь вы можете быстро найти нужный товар и добавить его в корзину прямо в Telegram.

🔎 *Как искать товары:*

• Введите артикул  
`801` — покажу все доступные цвета

• Введите артикул + цвет  
`801А Черная` — покажу конкретный товар с фото

• Введите название или бренд  
`Aihao` — покажу все товары этого бренда

📦 *Что умеет бот:*

✔ Быстрый поиск по каталогу  
✔ Фото товара  
✔ Проверка наличия  
✔ Добавление в корзину  
✔ Оформление заказа

👇 *Нажмите кнопку ниже, чтобы начать*
    """
    bot.reply_to(message, welcome_text, parse_mode='Markdown', reply_markup=get_main_menu())


@bot.message_handler(commands=['help'])
def send_help(message):
    help_text = """
❓ *Помощь по использованию бота*

🔎 *Поиск товаров*

Введите в чат:

• Артикул  
`801` — покажу все цвета

• Артикул + цвет  
`801А Черная` — конкретный товар с фото

• Название или бренд  
`Aihao` — покажу все товары этого бренда

🛒 *Работа с корзиной*

/cart — посмотреть корзину  
/checkout — оформить заказ

💡 *Подсказка*

Если не знаете точный артикул — введите  
несколько первых цифр или часть названия товара.
    """
    bot.send_message(message.chat.id, help_text, parse_mode='Markdown')


@bot.message_handler(commands=['cart'])
def show_cart(message):
    user_id = message.from_user.id
    cart = get_cart_for_display(user_id)

    if not cart:
        bot.send_message(message.chat.id, "🛒 Ваша корзина пуста")
        return

    response, total = format_cart(cart)

    markup = types.InlineKeyboardMarkup(row_width=2)
    btn_clear = types.InlineKeyboardButton("❌ Очистить", callback_data="cart_clear")
    btn_order = types.InlineKeyboardButton("✅ Оформить", callback_data="cart_order")
    markup.add(btn_clear, btn_order)

    # Убираем Markdown полностью
    bot.send_message(message.chat.id, response, parse_mode=None, reply_markup=markup)


@bot.message_handler(commands=['checkout'])
def checkout(message):
    user_id = message.from_user.id

    cart = get_cart(user_id)
    cart_copy = copy.deepcopy(cart)
    clear_cart(user_id)

    if not cart_copy:
        bot.send_message(message.chat.id, "🛒 Ваша корзина пуста")
        return

    send_order_to_admin(bot, user_id, cart_copy)
    bot.send_message(message.chat.id, "✅ Заказ оформлен! Менеджер свяжется с вами.")


@bot.message_handler(commands=['refresh'])
def refresh_cache_command(message):
    if message.from_user.id == ADMIN_ID:
        bot.reply_to(message, "🔄 Обновляю данные из Google Sheets...")
        if refresh_all_caches():
            bot.reply_to(message, "✅ Данные успешно обновлены!")
        else:
            bot.reply_to(message, "❌ Ошибка при обновлении данных")
    else:
        bot.reply_to(message, "❌ Нет прав")


@bot.message_handler(commands=['shop'])
def open_shop(message):
    """Открыть каталог в WebApp"""
    webapp_url = "https://unit-shop.netlify.app/"

    try:
        markup = types.InlineKeyboardMarkup()
        btn = types.InlineKeyboardButton(
            "🛍 Открыть каталог",
            web_app=types.WebAppInfo(url=webapp_url)
        )
        markup.add(btn)
        bot.send_message(
            message.chat.id,
            "🛍 *Нажмите кнопку, чтобы открыть каталог товаров*\n\n"
            "В каталоге вы можете:\n"
            "• Просматривать товары\n"
            "• Искать по артикулу\n"
            "• Добавлять в корзину\n"
            "• Оформлять заказ",
            parse_mode='Markdown',
            reply_markup=markup
        )
    except AttributeError:
        markup = types.InlineKeyboardMarkup()
        btn = types.InlineKeyboardButton(
            "🛍 Открыть каталог",
            url=webapp_url
        )
        markup.add(btn)
        bot.send_message(
            message.chat.id,
            "🛍 *Откройте каталог в браузере*\n\n"
            "Нажмите на кнопку, чтобы открыть каталог товаров.\n\n"
            f"Или перейдите по ссылке: {webapp_url}",
            parse_mode='Markdown',
            reply_markup=markup
        )


# ========== ФУНКЦИИ ДЛЯ КНОПОК ==========
def show_popular(message):
    products = get_cached_products()
    popular = products[:5] if products else []

    if not popular:
        bot.reply_to(message, "😕 Популярные товары временно отсутствуют")
        return

    bot.send_message(message.chat.id, "⭐ *Популярные товары:*", parse_mode='Markdown')

    for product in popular:
        response = format_product_message(product)
        markup = create_cart_buttons(product, 1, show_photo=True)
        bot.send_message(message.chat.id, response, parse_mode=None, reply_markup=markup)


def show_catalog(message):
    categories = get_categories_list()

    if not categories:
        bot.reply_to(message, "😕 Каталог временно пуст")
        return

    markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)

    for cat in categories:
        markup.add(types.KeyboardButton(cat))

    markup.add(types.KeyboardButton("🔙 В меню"))

    bot.send_message(
        message.chat.id,
        "📦 Выберите категорию:",
        reply_markup=markup
    )


def show_category_products(message, category):
    logger.info(f"📂 show_category_products вызвана, категория: '{category}'")

    all_categories = get_categories_list()
    category_normalized = category.strip().lower()

    exact_category = None
    for cat in all_categories:
        if cat.strip().lower() == category_normalized:
            exact_category = cat
            logger.info(f"✅ Найдено точное совпадение: '{exact_category}'")
            break

    if not exact_category:
        logger.warning(f"❌ Категория '{category}' не найдена в таблице!")
        bot.reply_to(message, f"😕 Категория '{category}' не найдена в каталоге")
        return

    subcategories = get_subcategories(exact_category)
    logger.info(f"📁 Подкатегории для '{exact_category}': {subcategories}")

    if subcategories:
        logger.info(f"Показываем подкатегории для '{exact_category}'")
        with nav_lock:
            user_navigation[message.from_user.id] = {
                'category': exact_category,
                'timestamp': time.time()
            }

        markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
        for sub in subcategories:
            markup.add(types.KeyboardButton(f"📁 {sub}"))
        markup.add(types.KeyboardButton("🔙 Назад"))

        bot.send_message(
            message.chat.id,
            f"📂 *{exact_category}*\n\nВыберите подкатегорию:",
            parse_mode='Markdown',
            reply_markup=markup
        )
        return

    logger.info(f"Нет подкатегорий, ищем товары в категории '{exact_category}'")

    products = get_products_by_category(exact_category)
    logger.info(f"📦 Найдено товаров в категории '{exact_category}': {len(products)}")

    if not products:
        bot.reply_to(message, f"😕 В категории '{exact_category}' пока нет товаров")
        return

    show_products_list_with_pagination(message, products, exact_category, None)


def show_subcategory_products(message, category, subcategory):
    logger.info(f"show_subcategory_products: категория '{category}', подкатегория '{subcategory}'")

    products = get_products_by_category(category, subcategory)
    logger.info(f"Найдено товаров: {len(products)}")

    if not products:
        bot.reply_to(message, f"😕 В подкатегории '{subcategory}' нет товаров")
        return

    show_products_list_with_pagination(message, products, category, subcategory)


def show_products_list_with_pagination(message, products, category, subcategory):
    user_id = message.from_user.id
    total_found = len(products)

    with catalog_lock:
        user_catalog_state[user_id] = {
            'category': category,
            'subcategory': subcategory,
            'offset': 0,
            'timestamp': time.time()
        }

    shown = min(10, total_found)

    if total_found > 0:
        bot.send_message(
            message.chat.id,
            f"📦 Найдено товаров: {total_found}\n📋 Показано: {shown}"
        )

    for product in products[:10]:
        response = format_product_message(product)
        markup = create_cart_buttons(product, 1, show_photo=True)
        bot.send_message(message.chat.id, response,
                         parse_mode=None, reply_markup=markup)

    if total_found > 10:
        remaining = total_found - 10
        markup = types.InlineKeyboardMarkup()
        btn_more = types.InlineKeyboardButton(
            f"➡️ Показать ещё ({remaining} осталось)",
            callback_data="more_catalog"
        )
        markup.add(btn_more)

        bot.send_message(
            message.chat.id,
            "👇 Показать ещё товары:",
            reply_markup=markup
        )


# ========== ОБРАБОТЧИКИ ДЛЯ INLINE КНОПОК ==========
def handle_add_callback(call, payload):
    """Обработка добавления товара"""
    user_id = call.from_user.id

    parts = payload.split('|')

    logger.debug(f"handle_add_callback: payload='{payload}', parts={parts}")

    if len(parts) >= 4 and parts[0] == 'a':
        article_encoded = parts[1]
        color_encoded = parts[2]
        try:
            quantity = int(parts[3])
        except:
            quantity = 1
    elif len(parts) >= 3:
        article_encoded = parts[0]
        color_encoded = parts[1]
        try:
            quantity = int(parts[2])
        except:
            quantity = 1
    else:
        logger.error(f"Ошибка формата callback_data: {payload}")
        bot.answer_callback_query(call.id, "❌ Ошибка формата")
        return

    article = article_encoded.replace('_', ' ')
    color = color_encoded.replace('_', ' ')

    logger.info(f"Декодировано: артикул='{article}', цвет='{color}', добавляем {quantity} шт")

    article = str(article).strip()
    color = clean_color(color)

    # Пробуем найти товар с разными вариантами артикула
    found_product = find_product_by_article_color(article, color)

    if not found_product:
        variants = [
            article,
            article.replace(' ', '-'),
            article.replace('-', ' '),
            article.replace(' ', ''),
            article.replace('-', ''),
        ]
        for variant in set(variants):
            found_product = find_product_by_article_color(variant, color)
            if found_product:
                logger.info(f"Найден по варианту: {variant}")
                break

    if not found_product:
        found_product = find_product_by_article_color(article_encoded, color_encoded)

    if not found_product:
        products_by_article = find_products_by_article(article)
        if not products_by_article:
            all_products = get_cached_products()
            for p in all_products:
                if article.lower() in p['article'].lower():
                    products_by_article.append(p)

        if products_by_article:
            logger.warning(f"Найдены товары с артикулом, похожим на '{article}':")
            color_list = []
            for p in products_by_article:
                p_color_clean = clean_color(p['color'])
                color_list.append(p_color_clean)
                logger.warning(f"  - {p['article']} | Цвет: {p['color']} (очищ: {p_color_clean})")

            available_colors = ', '.join(color_list[:5])
            bot.answer_callback_query(call.id, f"❌ Цвет не найден. Доступны: {available_colors}", show_alert=True)
        else:
            logger.warning(f"Товар не найден: {article}, {color}")
            bot.answer_callback_query(call.id, "❌ Товар не найден", show_alert=True)
        return

    if found_product['stock'] <= 0:
        bot.answer_callback_query(call.id, "❌ Товара нет в наличии", show_alert=True)
        return

    new_qty = add_to_cart(user_id, found_product, quantity)

    unit_text = 'пач' if found_product['pack'] > 1 else 'шт'
    logger.info(f"✅ Теперь в корзине: {new_qty} {unit_text} товара {found_product['article']}")

    notification = format_price_notification(found_product, new_qty, show_total=True)
    logger.info(f"🔔 Уведомление: {notification}")
    bot.answer_callback_query(call.id, notification, show_alert=False)

    if is_cart_message(call.message):
        updated_cart = get_cart_for_display(user_id)
        if updated_cart:
            new_response, new_total = format_cart(updated_cart)
            safe_edit_message_text(
                user_id,
                call.message.message_id,
                new_response,
                parse_mode='Markdown',
                reply_markup=call.message.reply_markup
            )
        else:
            safe_edit_message_text(user_id, call.message.message_id, "🛒 Корзина пуста")
    else:
        new_text = format_product_message(found_product)
        markup = create_cart_buttons(found_product, new_qty, show_photo=True)
        safe_edit_message_text(
            call.message.chat.id,
            call.message.message_id,
            new_text,
            parse_mode=None,
            reply_markup=markup
        )


def handle_remove_callback(call, payload):
    """Обработка удаления товара"""
    user_id = call.from_user.id

    parts = payload.split('|')

    logger.debug(f"handle_remove_callback: payload='{payload}', parts={parts}")

    if len(parts) >= 3 and parts[0] == 'r':
        article_encoded = parts[1]
        color_encoded = parts[2]
    elif len(parts) >= 2:
        article_encoded = parts[0]
        color_encoded = parts[1]
    else:
        logger.error(f"Ошибка формата callback_data: {payload}")
        bot.answer_callback_query(call.id, "❌ Ошибка формата")
        return

    article = article_encoded.replace('_', ' ')
    color = color_encoded.replace('_', ' ')

    logger.info(f"Декодировано для удаления: артикул='{article}', цвет='{color}'")

    article = str(article).strip()
    color = clean_color(color)

    found_product = find_product_by_article_color(article, color)

    if not found_product:
        variants = [
            article,
            article.replace(' ', '-'),
            article.replace('-', ' '),
            article.replace(' ', ''),
            article.replace('-', ''),
        ]
        for variant in set(variants):
            found_product = find_product_by_article_color(variant, color)
            if found_product:
                logger.info(f"Найден по варианту: {variant}")
                break

    if not found_product:
        found_product = find_product_by_article_color(article_encoded, color_encoded)

    if not found_product:
        logger.warning(f"Товар не найден для удаления: {article}, {color}")
        bot.answer_callback_query(call.id, "❌ Товар не найден", show_alert=True)
        return

    new_qty = remove_from_cart(user_id, found_product)

    unit_text = 'пач' if found_product['pack'] > 1 else 'шт'
    logger.info(f"✅ После удаления в корзине: {new_qty} {unit_text} товара {found_product['article']}")

    if is_cart_message(call.message):
        updated_cart = get_cart_for_display(user_id)
        if updated_cart:
            new_response, new_total = format_cart(updated_cart)
            safe_edit_message_text(
                user_id,
                call.message.message_id,
                new_response,
                parse_mode='Markdown',
                reply_markup=call.message.reply_markup
            )
        else:
            safe_edit_message_text(user_id, call.message.message_id, "🛒 Корзина пуста")

        if new_qty > 0:
            notification = format_price_notification(found_product, new_qty, show_total=True)
            bot.answer_callback_query(call.id, notification, show_alert=False)
        else:
            bot.answer_callback_query(call.id,
                                      f"➖ {found_product['article']} — {found_product['color']} удален из корзины",
                                      show_alert=False)
    else:
        if new_qty > 0:
            notification = format_price_notification(found_product, new_qty, show_total=True)
            logger.info(f"🔔 Уведомление об удалении: {notification}")
            bot.answer_callback_query(call.id, notification, show_alert=False)

            new_text = format_product_message(found_product)
            markup = create_cart_buttons(found_product, new_qty, show_photo=True)
            safe_edit_message_text(
                call.message.chat.id,
                call.message.message_id,
                new_text,
                parse_mode=None,
                reply_markup=markup
            )
        else:
            bot.answer_callback_query(call.id,
                                      f"➖ {found_product['article']} — {found_product['color']} удален из корзины",
                                      show_alert=False)

            new_text = format_product_message(found_product)
            markup = create_cart_buttons(found_product, 0, show_photo=True)
            safe_edit_message_text(
                call.message.chat.id,
                call.message.message_id,
                new_text,
                parse_mode=None,
                reply_markup=markup
            )


def handle_photo_callback(call, payload):
    """Обработка показа фото"""
    user_id = call.from_user.id

    parts = payload.split('|')

    logger.debug(f"handle_photo_callback: payload='{payload}', parts={parts}")

    if len(parts) >= 3 and parts[0] == 'p':
        article_encoded = parts[1]
        color_encoded = parts[2]
    elif len(parts) >= 2:
        article_encoded = parts[0]
        color_encoded = parts[1]
    else:
        logger.error(f"Ошибка формата callback_data: {payload}")
        bot.answer_callback_query(call.id, "❌ Ошибка формата")
        return

    article = article_encoded.replace('_', ' ')
    color = color_encoded.replace('_', ' ')

    logger.info(f"Запрос фото: артикул='{article}', цвет='{color}'")

    article = str(article).strip()
    color = clean_color(color)

    found_product = find_product_by_article_color(article, color)

    if not found_product:
        variants = [
            article,
            article.replace(' ', '-'),
            article.replace('-', ' '),
            article.replace(' ', ''),
            article.replace('-', ''),
        ]
        for variant in set(variants):
            found_product = find_product_by_article_color(variant, color)
            if found_product:
                logger.info(f"Найден по варианту: {variant}")
                break

    if not found_product:
        found_product = find_product_by_article_color(article_encoded, color_encoded)

    if not found_product:
        logger.warning(f"Товар не найден для фото: {article}, {color}")
        bot.answer_callback_query(call.id, "❌ Товар не найден", show_alert=True)
        return

    if found_product and found_product.get('photo'):
        try:
            bot.send_photo(
                chat_id=user_id,
                photo=found_product['photo'],
                caption=f"📸 *{found_product['article']}* — {found_product['color']}",
                parse_mode='Markdown'
            )
            bot.answer_callback_query(call.id, "✅ Фото загружено")
        except Exception as e:
            logger.error(f"Ошибка при отправке фото: {e}")
            bot.answer_callback_query(call.id, "❌ Не удалось загрузить фото")
    else:
        bot.answer_callback_query(call.id, "❌ Фото отсутствует")


def handle_cart_callback(call, payload):
    """Обработка действий с корзиной (очистка, оформление)"""
    user_id = call.from_user.id

    if payload == 'clear':
        clear_cart(user_id)
        bot.answer_callback_query(call.id, "🗑️ Корзина очищена")
        safe_edit_message_text(user_id, call.message.message_id, "🛒 Корзина пуста")

    elif payload == 'order':
        cart = get_cart(user_id)
        cart_to_send = copy.deepcopy(cart)
        clear_cart(user_id)

        if cart_to_send:
            try:
                send_order_to_admin(bot, user_id, cart_to_send)
                bot.answer_callback_query(call.id, "✅ Заказ отправлен!")
                safe_edit_message_text(
                    user_id,
                    call.message.message_id,
                    "✅ *Заказ оформлен!*\nМенеджер свяжется с вами в ближайшее время.",
                    parse_mode='Markdown'
                )
            except Exception as order_error:
                logger.error(f"Ошибка при отправке заказа: {order_error}")
                bot.answer_callback_query(call.id, "⚠️ Ошибка при отправке заказа")
        else:
            bot.answer_callback_query(call.id, "🛒 Ваша корзина пуста", show_alert=True)
            safe_edit_message_text(user_id, call.message.message_id, "🛒 Корзина пуста")


def handle_more_results(call):
    """Обработка кнопки 'Показать ещё' для поиска"""
    user_id = call.from_user.id

    with search_lock:
        data = user_search_results.get(user_id)

    if not data:
        bot.answer_callback_query(call.id, "❌ Результаты поиска устарели. Попробуйте поискать снова.")
        return

    results = data['results']
    current_offset = data['offset']
    new_offset = current_offset + 10

    next_items = results[current_offset:new_offset]

    if not next_items:
        bot.answer_callback_query(call.id, "✅ Это все товары")
        return

    with search_lock:
        user_search_results[user_id]['offset'] = new_offset
        user_search_results[user_id]['timestamp'] = time.time()

    for product in next_items:
        response = format_product_message(product)
        markup = create_cart_buttons(product, 1, show_photo=True)
        bot.send_message(call.message.chat.id, response,
                         parse_mode=None, reply_markup=markup)

    remaining = len(results) - new_offset

    if remaining > 0:
        markup = types.InlineKeyboardMarkup()
        btn_more = types.InlineKeyboardButton(
            f"➡️ Показать ещё ({remaining} осталось)",
            callback_data="more_results"
        )
        markup.add(btn_more)

        bot.send_message(
            call.message.chat.id,
            f"👇 Ещё {min(10, remaining)} товаров из {remaining}:",
            reply_markup=markup
        )
    else:
        bot.send_message(call.message.chat.id, "✅ Все товары показаны")

    try:
        bot.delete_message(call.message.chat.id, call.message.message_id)
    except:
        pass

    bot.answer_callback_query(call.id)


def handle_more_catalog(call):
    """Обработка кнопки 'Показать ещё' для каталога"""
    user_id = call.from_user.id

    with catalog_lock:
        state = user_catalog_state.get(user_id)

    if not state:
        bot.answer_callback_query(call.id, "❌ Данные устарели. Пожалуйста, выберите категорию заново.")
        return

    category = state['category']
    subcategory = state['subcategory']
    current_offset = state['offset']
    new_offset = current_offset + 10

    if subcategory:
        all_products = get_products_by_category(category, subcategory)
    else:
        all_products = get_products_by_category(category)

    total_found = len(all_products)

    if new_offset >= total_found:
        bot.answer_callback_query(call.id, "✅ Это все товары")
        return

    next_items = all_products[current_offset:new_offset]

    if not next_items:
        bot.answer_callback_query(call.id, "✅ Это все товары")
        return

    with catalog_lock:
        user_catalog_state[user_id]['offset'] = new_offset
        user_catalog_state[user_id]['timestamp'] = time.time()

    for product in next_items:
        response = format_product_message(product)
        markup = create_cart_buttons(product, 1, show_photo=True)
        bot.send_message(call.message.chat.id, response,
                         parse_mode=None, reply_markup=markup)

    remaining = total_found - new_offset

    if remaining > 0:
        markup = types.InlineKeyboardMarkup()
        btn_more = types.InlineKeyboardButton(
            f"➡️ Показать ещё ({remaining} осталось)",
            callback_data="more_catalog"
        )
        markup.add(btn_more)

        bot.send_message(
            call.message.chat.id,
            f"👇 Ещё {min(10, remaining)} товаров из {remaining}:",
            reply_markup=markup
        )
    else:
        bot.send_message(call.message.chat.id, "✅ Все товары показаны")

    try:
        bot.delete_message(call.message.chat.id, call.message.message_id)
    except:
        pass

    bot.answer_callback_query(call.id)


# ========== ОБРАБОТЧИК WEBAPP ДАННЫХ ==========
@bot.message_handler(content_types=['web_app_data'])
def handle_web_app_data(message):
    """Обработка данных из WebApp"""
    try:
        data = json.loads(message.web_app_data.data)
        action = data.get('action')
        user_id = message.from_user.id

        logger.info(f"WebApp данные от {user_id}: {action}")

        if action == 'get_products':
            category = data.get('category', 'all')
            search = data.get('search', '')
            offset = data.get('offset', 0)
            limit = data.get('limit', 20)

            products = get_products_for_webapp(category, search, offset, limit)
            categories = get_categories_list()

            response = json.dumps({
                'products': products,
                'categories': ['all'] + categories
            })
            bot.send_message(message.chat.id, response)

        elif action == 'get_cart':
            cart = get_cart_for_display(user_id)
            cart_data = {}
            for key, item in cart.items():
                product = item['product']
                cart_data[key] = {
                    'article': product.get('article'),
                    'name': product.get('name'),
                    'color': product.get('color'),
                    'quantity': item['quantity'],
                    'price': product.get('effective_price'),
                    'photo': product.get('photo', '')
                }
            response = json.dumps({'cart': cart_data})
            bot.send_message(message.chat.id, response)

        elif action == 'select_product':
            article = data.get('article')
            color = data.get('color')
            product = find_product_by_article_color(article, color)

            if product:
                markup = create_cart_buttons(product, 1, show_photo=True)
                response_text = format_product_message(product)
                bot.send_message(message.chat.id, response_text, reply_markup=markup)
            else:
                bot.send_message(message.chat.id, "❌ Товар не найден")

        elif action == 'open_cart':
            show_cart(message)

        elif action == 'add_to_cart':
            article = data.get('article')
            color = data.get('color')
            quantity = data.get('quantity', 1)
            product = find_product_by_article_color(article, color)

            if product and product.get('stock', 0) >= quantity:
                add_to_cart(user_id, product, quantity)
                bot.send_message(message.chat.id, f"✅ {product['article']} добавлен в корзину!")
            else:
                bot.send_message(message.chat.id, "❌ Товар недоступен")

        elif action == 'load_more':
            category = data.get('category', 'all')
            search = data.get('search', '')
            offset = data.get('offset', 0)
            limit = data.get('limit', 20)

            products = get_products_for_webapp(category, search, offset, limit)
            response = json.dumps({'products': products})
            bot.send_message(message.chat.id, response)

    except Exception as e:
        logger.error(f"Ошибка обработки WebApp данных: {e}", exc_info=True)
        bot.send_message(message.chat.id, "❌ Ошибка обработки запроса")


# ========== ОБРАБОТЧИК ТЕКСТОВЫХ КНОПОК ==========
@bot.message_handler(
    func=lambda message: message.text in ["📦 Каталог", "🔍 Поиск", "🛒 Корзина", "⭐ Популярное", "🔙 В меню", "🔙 Назад",
                                          "📞 Связаться с оператором",
                                          "🛍 Web Каталог"] or message.text in get_categories_list() or message.text.startswith(
        "📁"))
def handle_buttons(message):
    user_id = message.from_user.id

    logger.debug(f"handle_buttons: message.text = '{message.text}'")

    if message.text == "🔙 В меню":
        bot.send_message(
            message.chat.id,
            "🔙 *Главное меню*",
            parse_mode='Markdown',
            reply_markup=get_main_menu()
        )
        return

    elif message.text == "🔙 Назад":
        show_catalog(message)
        return

    elif message.text == "🔍 Поиск":
        bot.reply_to(message, "🔍 Введите артикул или название товара:")

    elif message.text == "🛒 Корзина":
        show_cart(message)

    elif message.text == "⭐ Популярное":
        show_popular(message)

    elif message.text == "📦 Каталог":
        show_catalog(message)

    elif message.text == "🛍 Web Каталог":
        open_shop(message)

    elif message.text == "📞 Связаться с оператором":
        support_text = """
📞 *Связь с оператором*

Если у вас возникли вопросы по заказу, 
сложности с выбором товара или нужна помощь:

• Напишите нам: @unit_support
• Или позвоните: +380 67 123 45 67

Мы работаем: Пн-Пт 9:00-18:00

💡 *Совет:* Если у вас есть заказ, укажите его номер для быстрого решения вопроса.
        """
        bot.send_message(message.chat.id, support_text, parse_mode='Markdown')

    else:
        categories = get_categories_list()
        if message.text in categories:
            category = message.text
            logger.info(f"Нажата категория: '{category}'")
            show_category_products(message, category)
        elif message.text.startswith("📁"):
            subcategory = message.text[2:].strip()
            logger.info(f"Выбрана подкатегория: '{subcategory}'")
            with nav_lock:
                nav_data = user_navigation.get(user_id, {})
                category = nav_data.get('category')
            if category:
                show_subcategory_products(message, category, subcategory)
            else:
                bot.reply_to(message, "❌ Ошибка навигации. Начните с выбора категории.")
        else:
            logger.debug(f"Сообщение не распознано: '{message.text}'")


# ========== ОБРАБОТЧИК INLINE КНОПОК ==========
@bot.callback_query_handler(func=lambda call: True)
def handle_general_callback(call):
    """Главный обработчик всех callback запросов (корзина, фото, пагинация)"""
    try:
        logger.debug(f"📨 Получен callback: {call.data}")

        if call.data == "more_results":
            handle_more_results(call)
            return
        elif call.data == "more_catalog":
            handle_more_catalog(call)
            return
        elif call.data == "noop":
            bot.answer_callback_query(call.id)
            return

        if call.data.startswith("cart_"):
            action_payload = call.data.split('_')[1]
            handle_cart_callback(call, action_payload)
            return

        action, payload = parse_callback_data(call.data)
        logger.debug(f"🔍 Action: {action}, Payload: {payload}")

        if action in callback_handlers:
            callback_handlers[action](call, payload)
        else:
            logger.warning(f"⚠️ Неизвестный action: {action} в {call.data}")
            bot.answer_callback_query(call.id, "⚠️ Команда не распознана")

    except Exception as e:
        logger.error(f"❌ Ошибка в handle_general_callback: {e}", exc_info=True)
        try:
            bot.answer_callback_query(call.id, "⚠️ Ошибка обработки нажатия")
        except:
            pass


# ========== ОБРАБОТЧИК ПОИСКА (ТЕКСТОВЫЙ ВВОД) ==========
@bot.message_handler(func=lambda message: True)
def handle_text_search(message):
    """Поиск товара по артикулу или названию"""
    if message.text.startswith('/'): return

    query = message.text.strip()
    if len(query) < 2: return

    logger.info(f"🔎 Поиск: '{query}'")
    search_data = find_product(query)

    if isinstance(search_data, tuple):
        results, exact_mode = search_data
    else:
        results, exact_mode = search_data, False

    if not results:
        bot.reply_to(message, f"😕 По запросу *'{query}'* ничего не найдено.", parse_mode='Markdown')
        return

    if exact_mode:
        product = results[0]
        response = format_detailed_product_message(product)
        markup = create_cart_buttons(product, 1, show_photo=False)
        if product.get('photo'):
            try:
                bot.send_photo(message.chat.id, product['photo'], caption=response, parse_mode='Markdown',
                               reply_markup=markup)
                return
            except:
                pass
        bot.send_message(message.chat.id, response, parse_mode='Markdown', reply_markup=markup)
        return

    user_id = message.from_user.id
    with search_lock:
        user_search_results[user_id] = {'results': results, 'offset': 10, 'timestamp': time.time()}

    bot.send_message(message.chat.id, f"🔍 Найдено: {len(results)}. Показываю первые 10:")
    for product in results[:10]:
        bot.send_message(message.chat.id, format_product_message(product),
                         reply_markup=create_cart_buttons(product, 1, show_photo=True))

    if len(results) > 10:
        markup = types.InlineKeyboardMarkup()
        markup.add(types.InlineKeyboardButton(f"➡️ Показать ещё ({len(results) - 10})", callback_data="more_results"))
        bot.send_message(message.chat.id, "👇 Остальные результаты:", reply_markup=markup)


# ========== ЗАПУСК ==========
if __name__ == "__main__":
    try:
        bot.remove_webhook()
        logger.info("✅ Бот запущен!")
        logger.info("🛍 WebApp каталог доступен по команде /shop")
        bot.infinity_polling(timeout=60, long_polling_timeout=20)
    except Exception as e:
        logger.error(f"💥 Критическая ошибка: {e}")
        time.sleep(5)

# ========== ЭКСПОРТ ДЛЯ ИМПОРТА В ДРУГИЕ МОДУЛИ ==========
# Экспортируем объект bot для импорта в другие модули (например, server.py)
bot_instance = bot