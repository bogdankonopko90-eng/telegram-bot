# search.py
from config import COLOR_MAP
from sheets import get_cached_products, find_products_by_article, get_colors_list
from utils import normalize_text


def find_product(query):
    """
    Поиск товара по запросу
    Возвращает (results, exact_mode)
    - results: список найденных товаров
    - exact_mode: True если найден точный товар (артикул + цвет)
    """
    all_products = get_cached_products()
    query_lower = query.lower().strip().replace('ё', 'е')
    query_parts = query_lower.split()
    exact_mode = False
    color_keyword = None

    # Получаем динамический список цветов
    colors = get_colors_list()
    # Добавляем цвета с эмодзи из COLOR_MAP для обратной совместимости
    color_variants = colors + [v.replace('🎨', '').strip() for v in COLOR_MAP.values()]
    # Создаем множество для быстрого поиска
    color_set = set(c.lower() for c in color_variants)

    # Проверяем, является ли последнее слово цветом
    if len(query_parts) > 1 and query_parts[-1] in color_set:
        exact_mode = True
        color_keyword = query_parts[-1].lower().replace('ё', 'е')

    results = []

    if exact_mode:
        article_part = query_parts[0]
        article_part_norm = normalize_text(article_part)

        # Ищем по артикулу (используем индекс)
        products_by_article = find_products_by_article(article_part)
        if products_by_article:
            for product in products_by_article:
                name_lower = product['name'].lower().replace('ё', 'е')
                if (color_keyword in name_lower and
                        (product['article_norm'].startswith(article_part_norm) or
                         article_part_norm in product['article_norm'])):
                    results.append(product)
            return results, exact_mode

        # Если не нашли по точному артикулу, ищем по всем товарам
        for product in all_products:
            name_lower = product['name'].lower().replace('ё', 'е')
            if (color_keyword in name_lower and
                    (product['article_norm'].startswith(article_part_norm) or
                     article_part_norm in product['article_norm'])):
                results.append(product)
        return results, exact_mode

    # Обычный поиск
    query_norm = normalize_text(query_lower)

    # Сначала ищем по артикулу (используем индекс для быстрого поиска)
    for product in all_products:
        if product['article_norm'].startswith(query_norm):
            results.append(product)
            # Ограничиваем количество результатов для производительности
            if len(results) >= 100:
                break

    # Если ничего не нашли по артикулу, ищем по названию
    if not results:
        for product in all_products:
            if query_norm in product['name_norm']:
                results.append(product)
            if len(results) >= 100:
                break
        results.sort(key=lambda x: x['name_norm'].count(query_norm), reverse=True)

    # Если всё ещё ничего нет, ищем частичные совпадения по артикулу
    if not results:
        for product in all_products:
            if query_norm in product['article_norm']:
                results.append(product)
            if len(results) >= 100:
                break

    return results, exact_mode