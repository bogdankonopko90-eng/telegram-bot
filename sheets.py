# sheets.py
import gspread
import time
import threading
import logging
from oauth2client.service_account import ServiceAccountCredentials
from config import GOOGLE_CREDS_JSON, SPREADSHEET_ID, CACHE_TTL, COLOR_MAP, CURRENCY
from utils import normalize_text, clean_color

logger = logging.getLogger(__name__)

gs_client = None
gs_client_lock = threading.Lock()

raw_cache = {'data': None, 'timestamp': 0, 'lock': threading.Lock()}
products_cache = {
    'data': None,
    'article_index': None,
    'category_index': None,
    'categories': None,
    'colors': None,
    'timestamp': 0,
    'lock': threading.Lock()
}


def get_google_sheet():
    global gs_client
    if gs_client is None:
        with gs_client_lock:
            if gs_client is None:
                logger.info("Создаём клиент Google Sheets...")
                scope = ["https://spreadsheets.google.com/feeds", "https://www.googleapis.com/auth/drive"]
                credentials = ServiceAccountCredentials.from_json_keyfile_dict(GOOGLE_CREDS_JSON, scope)
                gs_client = gspread.authorize(credentials)
                logger.info("Клиент Google Sheets создан")
    return gs_client.open_by_key(SPREADSHEET_ID).sheet1


def reset_gs_client():
    global gs_client
    with gs_client_lock:
        gs_client = None
        logger.info("Клиент Google Sheets сброшен")
    return get_google_sheet()


def refresh_raw_cache():
    """Обновление сырых данных с повторными попытками при ошибке"""
    logger.info("Загружаем данные из Google Sheets")

    max_retries = 3
    for attempt in range(max_retries):
        try:
            sheet = get_google_sheet()
            all_rows = sheet.get_all_values()
            with raw_cache['lock']:
                raw_cache['data'] = all_rows
                raw_cache['timestamp'] = time.time()
            logger.info(f"Загружено {len(all_rows)} строк")
            return True
        except Exception as e:
            logger.error(f"Ошибка загрузки (попытка {attempt + 1}/{max_retries}): {e}")
            if attempt < max_retries - 1:
                time.sleep(2)
            else:
                logger.error(f"Не удалось загрузить данные после {max_retries} попыток")
                return False
    return False


def parse_product_from_row(row, headers):
    """Парсит строку таблицы в словарь товара"""
    try:
        clean_headers = [h.strip() for h in headers]
        data = dict(zip(clean_headers, row))

        article = str(data.get('Артикул', '')).strip()
        if not article:
            return None

        active = str(data.get('Активен', 'true')).lower().strip() == 'true'

        price = float(str(data.get('Цена', '0')).replace(',', '.'))
        pack = int(float(str(data.get('Штук в пачке', '1')).replace(',', '.')))
        stock = int(float(str(data.get('Остаток', '0')).replace(',', '.')))

        sale_price = 0.0
        if data.get('Акция'):
            try:
                sale_price = float(str(data.get('Акция')).replace(',', '.'))
            except:
                sale_price = 0.0

        effective_price = sale_price if sale_price > 0 else price

        product = {
            'article': article,
            'name': str(data.get('Название товара', '')).strip(),
            'price': price,
            'effective_price': effective_price,
            'pack': pack,
            'pack_price': effective_price * pack,
            'stock': stock,
            'category': str(data.get('Категория', '')).strip(),
            'subcategory': str(data.get('Подкатегория', '')).strip(),
            'photo': str(data.get('Фото', '')).strip(),
            'sale_price': sale_price,
            'active': active
        }

        name_lower = product['name'].lower()
        product['color'] = '🎨 Другой'
        for key, value in COLOR_MAP.items():
            if key in name_lower:
                product['color'] = value
                break

        product['article_norm'] = normalize_text(product['article'])
        product['name_norm'] = normalize_text(product['name'])

        return product
    except Exception as e:
        logger.error(f"Ошибка парсинга строки: {e}, строка: {row[:3] if row else 'пустая'}")
        return None


def get_cached_products():
    """Получение кэшированных товаров с оптимизированной блокировкой"""
    current_time = time.time()

    need_refresh = False
    with products_cache['lock']:
        if (products_cache['data'] is None or
                current_time - products_cache['timestamp'] >= CACHE_TTL):
            need_refresh = True

    if need_refresh:
        with raw_cache['lock']:
            if (raw_cache['data'] is None or
                    current_time - raw_cache['timestamp'] >= CACHE_TTL):
                refresh_raw_cache()
            all_rows = raw_cache['data']

        if not all_rows or len(all_rows) <= 1:
            return []

        logger.info(f"Обрабатываем {len(all_rows) - 1} строк...")
        headers = all_rows[0]
        data_rows = all_rows[1:]

        processed_products = []
        article_index = {}
        category_index = {}
        categories_set = set()
        colors_set = set()

        for row in data_rows:
            if len(row) < len(headers):
                row = row + [''] * (len(headers) - len(row))

            product = parse_product_from_row(row, headers)

            if product and product['active']:
                processed_products.append(product)

                if product['article'] not in article_index:
                    article_index[product['article']] = []
                article_index[product['article']].append(product)

                category = product['category']
                sub = product['subcategory']
                if category:
                    categories_set.add(category)
                    if category not in category_index:
                        category_index[category] = {}
                    if sub not in category_index[category]:
                        category_index[category][sub] = []
                    category_index[category][sub].append(product)

                color_clean = clean_color(product['color'])
                colors_set.add(color_clean)

        with products_cache['lock']:
            products_cache['data'] = processed_products
            products_cache['article_index'] = article_index
            products_cache['category_index'] = category_index
            products_cache['categories'] = sorted(categories_set)
            products_cache['colors'] = sorted(colors_set)
            products_cache['timestamp'] = current_time

        logger.info(f"Обработано {len(processed_products)} активных товаров")
        logger.info(f"Категорий: {len(category_index)}, Артикулов: {len(article_index)}")
        logger.info(f"Цветов: {len(colors_set)}")

    with products_cache['lock']:
        return products_cache['data']


def get_colors_list():
    """Возвращает список уникальных цветов из товаров"""
    with products_cache['lock']:
        if products_cache['colors'] is not None:
            return products_cache['colors']

    products = get_cached_products()
    colors = set()
    for p in products:
        color_clean = clean_color(p['color'])
        colors.add(color_clean)

    result = sorted(colors)
    with products_cache['lock']:
        products_cache['colors'] = result

    return result


def refresh_all_caches():
    """Принудительное обновление кэшей"""
    logger.info("Принудительное обновление кэшей")
    raw_ok = refresh_raw_cache()
    if raw_ok:
        with products_cache['lock']:
            products_cache['data'] = None
            products_cache['article_index'] = None
            products_cache['category_index'] = None
            products_cache['categories'] = None
            products_cache['colors'] = None
            products_cache['timestamp'] = 0
        logger.info("Кэши обновлены")
        return True
    return False


def background_cache_updater():
    """Фоновое обновление кэша"""
    while True:
        time.sleep(CACHE_TTL)
        refresh_all_caches()


def find_product_by_article_color(article, color):
    """Поиск товара по артикулу и цвету с улучшенной отладкой"""
    logger.debug(f"🔍 Поиск товара: артикул='{article}', цвет='{color}'")

    article_clean = article.strip()
    color_clean = color.strip()

    products = get_cached_products()

    if not products:
        logger.warning("Нет товаров в кэше")
        return None

    # Нормализуем артикул для поиска (убираем пробелы, дефисы, приводим к нижнему регистру)
    article_normalized = article_clean.lower().replace(' ', '').replace('-', '').replace('_', '')

    # Сначала ищем точное совпадение
    for p in products:
        p_color_clean = clean_color(p['color'])
        if p['article'] == article_clean and p_color_clean == color_clean:
            logger.debug(f"✅ Найден товар (точное совпадение): {p['article']} - {p['color']}")
            return p

    # Ищем по нормализованному артикулу
    for p in products:
        p_article_normalized = p['article'].lower().replace(' ', '').replace('-', '').replace('_', '')
        p_color_clean = clean_color(p['color'])

        if p_article_normalized == article_normalized and p_color_clean == color_clean:
            logger.debug(f"✅ Найден товар (нормализованный): {p['article']} - {p['color']}")
            return p

    # Ищем по артикулу без учета цвета (для отладки)
    matching_articles = []
    for p in products:
        p_article_normalized = p['article'].lower().replace(' ', '').replace('-', '').replace('_', '')
        if p_article_normalized == article_normalized:
            matching_articles.append(p)

    if matching_articles:
        logger.warning(f"Найдены товары с артикулом, похожим на '{article_clean}':")
        for p in matching_articles:
            p_color_clean = clean_color(p['color'])
            logger.warning(
                f"  - {p['article']} | Цвет: '{p['color']}' (очищ: '{p_color_clean}') | Ищем цвет: '{color_clean}'")
    else:
        # Показываем похожие артикулы для отладки
        similar_articles = []
        for p in products[:50]:
            if article_clean.lower() in p['article'].lower() or p['article'].lower() in article_clean.lower():
                similar_articles.append(p['article'])
        if similar_articles:
            logger.warning(f"Похожие артикулы: {similar_articles[:10]}")

    logger.warning(f"❌ Товар не найден: артикул='{article}', цвет='{color}'")
    return None


def find_products_by_article(article):
    """Поиск всех товаров по артикулу"""
    with products_cache['lock']:
        if 'article_index' in products_cache and products_cache['article_index']:
            return products_cache['article_index'].get(article, [])

    products = get_cached_products()
    return [p for p in products if p['article'] == article]


def get_categories_list():
    """Возвращает список уникальных категорий из кэша"""
    with products_cache['lock']:
        if products_cache['categories'] is not None:
            return products_cache['categories']

    products = get_cached_products()
    categories = sorted(set(p['category'] for p in products if p['category']))

    with products_cache['lock']:
        products_cache['categories'] = categories

    return categories


def get_subcategories(category):
    """Возвращает список уникальных подкатегорий для заданной категории"""
    category_clean = category.strip()
    category_norm = category_clean.lower()

    logger.debug(f"Поиск подкатегорий для: '{category_clean}'")

    with products_cache['lock']:
        if 'category_index' in products_cache and products_cache['category_index']:
            for cat_key, sub_dict in products_cache['category_index'].items():
                if cat_key.strip().lower() == category_norm:
                    subs = [s for s in sub_dict.keys() if s and s.strip() != '']
                    logger.debug(f"Подкатегории из индекса для '{category}': {subs}")
                    return sorted(subs)

    products = get_cached_products()
    subcategories = set()

    for product in products:
        product_category = product.get('category', '').strip()
        product_subcategory = product.get('subcategory', '').strip()

        if product_category and product_subcategory:
            if product_category.lower() == category_norm:
                subcategories.add(product_subcategory)
                logger.debug(f"  Найдена подкатегория: '{product_subcategory}'")

    result = sorted(subcategories)
    logger.info(f"Для категории '{category}' найдено подкатегорий: {len(result)}")
    return result


def get_products_by_category(category, subcategory=None):
    """Возвращает товары по точному совпадению категории"""
    logger.info(f"🔍 Поиск товаров: категория='{category}', подкатегория='{subcategory}'")

    products = get_cached_products()

    if not products:
        logger.warning("Нет товаров в кэше")
        return []

    category_clean = category.strip()
    category_norm = category_clean.lower()

    logger.info(f"Ищем категорию: '{category_clean}' (норм: '{category_norm}')")

    filtered_products = []

    for product in products:
        product_category = product.get('category', '')
        if not product_category:
            continue

        product_category_clean = product_category.strip()
        product_category_norm = product_category_clean.lower()

        if product_category_norm == category_norm:
            if subcategory:
                product_subcategory = product.get('subcategory', '').strip()
                subcategory_clean = subcategory.strip()

                if product_subcategory.lower() == subcategory_clean.lower():
                    filtered_products.append(product)
            else:
                filtered_products.append(product)

    filtered_products.sort(key=lambda x: x.get('name', ''))

    logger.info(f"✅ Найдено товаров в категории '{category}': {len(filtered_products)}")

    if filtered_products:
        logger.debug(f"Первые товары в категории:")
        for i, p in enumerate(filtered_products[:5]):
            logger.debug(f"  {i + 1}. {p.get('article')} - {p.get('name')}")
    else:
        logger.warning(f"⚠️ Нет товаров в категории '{category}'")
        all_cats = set()
        for p in products[:100]:
            if p.get('category'):
                all_cats.add(p.get('category').strip())
        logger.debug(f"Примеры категорий: {sorted(all_cats)[:10]}")

    return filtered_products


def debug_category_products(category):
    """Отладочная функция для проверки товаров в категории"""
    products = get_cached_products()
    category_clean = category.strip()
    category_norm = category_clean.lower()

    logger.info(f"🐛 Отладка категории '{category}':")

    found = []
    for product in products:
        product_category = product.get('category', '').strip()
        if product_category:
            product_category_norm = product_category.lower()
            if product_category_norm == category_norm:
                found.append(product)
                logger.info(f"  Найден: {product.get('article')} - {product.get('name')}")

    if not found:
        logger.warning(f"  ⚠️ Нет товаров в категории '{category}'")
        all_categories = set()
        for product in products:
            cat = product.get('category', '').strip()
            if cat:
                all_categories.add(cat)
        logger.info(f"  Доступные категории: {sorted(all_categories)}")

    return found


def get_category_statistics():
    """Возвращает статистику по категориям для отладки"""
    products = get_cached_products()
    stats = {}

    for product in products:
        category = product.get('category', '').strip()
        if category:
            if category not in stats:
                stats[category] = {
                    'total': 0,
                    'with_subcategory': 0,
                    'subcategories': set()
                }

            stats[category]['total'] += 1

            subcategory = product.get('subcategory', '').strip()
            if subcategory:
                stats[category]['with_subcategory'] += 1
                stats[category]['subcategories'].add(subcategory)

    return stats