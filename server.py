# server.py - с автоматическим поиском свободного порта
import os
import sys
import json
import logging
import threading
import socket
from flask import Flask, request, jsonify
from flask_cors import CORS
import telebot

# Настройка логирования
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Добавляем путь к проекту
sys.path.append(os.path.dirname(__file__))

# Импорты из проекта
from config import TOKEN
from sheets import get_cached_products, get_categories_list
from cart import get_cart, add_to_cart, clear_cart, get_cart_for_display, format_cart, send_order_to_admin
from utils import create_cart_buttons, format_product_message, escape_markdown, clean_color
from search import find_product

# Импортируем бота
try:
    from bot import bot_instance as bot
except ImportError:
    bot = telebot.TeleBot(TOKEN)
    logger.info("Создан новый экземпляр бота")

# Создаем Flask приложение
app = Flask(__name__)

# ========== НАСТРОЙКА CORS ==========
CORS(app, resources={
    r"/*": {
        "origins": "*",
        "methods": ["GET", "POST", "OPTIONS", "PUT", "DELETE"],
        "allow_headers": ["Content-Type", "Authorization", "ngrok-skip-browser-warning"]
    }
})


@app.after_request
def after_request(response):
    response.headers['Access-Control-Allow-Origin'] = '*'
    response.headers['Access-Control-Allow-Methods'] = 'GET, POST, OPTIONS'
    response.headers['Access-Control-Allow-Headers'] = 'Content-Type, ngrok-skip-browser-warning'
    return response


# ========== ФУНКЦИЯ ДЛЯ ПОИСКА СВОБОДНОГО ПОРТА ==========
def find_free_port(start_port=5000, max_attempts=10):
    """Ищет свободный порт, начиная с start_port"""
    for port in range(start_port, start_port + max_attempts):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind(('0.0.0.0', port))
                return port
        except OSError:
            logger.warning(f"Порт {port} занят, пробуем следующий...")
            continue
    raise RuntimeError("Не удалось найти свободный порт")


# ========== API МАРШРУТЫ ==========
@app.route('/products', methods=['GET', 'OPTIONS'])
def get_products():
    if request.method == 'OPTIONS':
        response = jsonify({'status': 'ok'})
        response.headers['Access-Control-Allow-Origin'] = '*'
        return response, 200

    try:
        category = request.args.get('category', 'all')
        search = request.args.get('search', '')
        offset = int(request.args.get('offset', 0))
        limit = int(request.args.get('limit', 20))

        logger.info(f"Запрос: категория={category}, поиск={search}")

        all_products = get_cached_products()

        filtered = []
        for p in all_products:
            if category != 'all' and p.get('category') != category:
                continue
            if search:
                s = search.lower()
                article = p.get('article', '').lower()
                name = p.get('name', '').lower()
                if s not in article and s not in name:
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
                'pack': p.get('pack', 1),
                'category': p.get('category')
            })

        response_data = {
            'products': result,
            'categories': ['all'] + get_categories_list(),
            'total': len(filtered),
            'has_more': offset + limit < len(filtered)
        }

        response = jsonify(response_data)
        response.headers['Access-Control-Allow-Origin'] = '*'
        return response

    except Exception as e:
        logger.error(f"Ошибка в API: {e}", exc_info=True)
        return jsonify({'error': str(e)}), 500


@app.route('/health', methods=['GET', 'OPTIONS'])
def health():
    if request.method == 'OPTIONS':
        response = jsonify({'status': 'ok'})
        response.headers['Access-Control-Allow-Origin'] = '*'
        return response, 200

    response = jsonify({'status': 'ok'})
    response.headers['Access-Control-Allow-Origin'] = '*'
    return response


# ========== ЗАПУСК БОТА ==========
def run_bot():
    try:
        logger.info("Запуск бота в polling режиме...")
        bot.remove_webhook()
        bot.infinity_polling(timeout=60, long_polling_timeout=20)
    except Exception as e:
        logger.error(f"Ошибка бота: {e}", exc_info=True)


if __name__ == '__main__':
    # Запускаем бота в фоновом потоке
    bot_thread = threading.Thread(target=run_bot, daemon=True)
    bot_thread.start()
    logger.info("Бот запущен в фоновом потоке")

    # Ищем свободный порт
    requested_port = int(os.environ.get('PORT', 5000))
    try:
        free_port = find_free_port(start_port=requested_port)
        if free_port != requested_port:
            logger.info(f"Порт {requested_port} занят, используем порт {free_port}")
    except RuntimeError as e:
        logger.error(str(e))
        sys.exit(1)

    logger.info(f"Запуск Flask сервера на порту {free_port}")
    app.run(host='0.0.0.0', port=free_port, debug=False)