# webapp_api.py
from flask import Flask, request, jsonify
from flask_cors import CORS
from sheets import get_cached_products, get_categories_list
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = Flask(__name__)
CORS(app)  # Разрешаем запросы с любого источника


@app.route('/products', methods=['GET'])
def get_products():
    """API для получения товаров"""
    try:
        category = request.args.get('category', 'all')
        search = request.args.get('search', '')
        offset = int(request.args.get('offset', 0))
        limit = int(request.args.get('limit', 20))

        logger.info(f"Запрос: категория={category}, поиск={search}, offset={offset}, limit={limit}")

        all_products = get_cached_products()

        filtered = []
        for p in all_products:
            # Фильтр по категории
            if category != 'all' and p.get('category') != category:
                continue

            # Фильтр по поиску
            if search:
                s = search.lower()
                article = p.get('article', '').lower()
                name = p.get('name', '').lower()
                if s not in article and s not in name:
                    continue

            filtered.append(p)

        # Пагинация
        paginated = filtered[offset:offset + limit]

        # Форматируем для ответа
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
                'pack': p.get('pack', 1),
                'category': p.get('category')
            })

        response = {
            'products': result,
            'categories': ['all'] + get_categories_list(),
            'total': len(filtered),
            'has_more': offset + limit < len(filtered)
        }

        logger.info(f"Возвращено {len(result)} товаров")
        return jsonify(response)

    except Exception as e:
        logger.error(f"Ошибка в API: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/health', methods=['GET'])
def health():
    """Проверка работоспособности API"""
    return jsonify({'status': 'ok'})


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True)