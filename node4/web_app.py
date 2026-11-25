"""Browser kiosk: choose a vehicle, review a server quote, then confirm explicitly."""
from __future__ import annotations

import secrets
import threading
import time
from flask import Flask, abort, jsonify, render_template_string, request, session
from domain import DIGITS, new_request, new_confirmation, valid_plate, valid_quote, valid_result

PAGE = r'''<!doctype html>
<html lang="ko">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>스마트 주차 정산</title>
    <style>
        * { box-sizing: border-box; }
        body { margin: 0; color: #141414; background: #fff; font: 17px/1.4 system-ui, sans-serif; }
        main { max-width: 1020px; margin: 0 auto; padding: 31px 32px 24px; }
        header { margin-bottom: 29px; }
        h1 { margin: 0 0 7px; font-size: 37px; line-height: 1.2; letter-spacing: -.045em; }
        .connection { margin: 0; font-size: 16px; }
        .connection .connected { color: #137a3e; font-weight: 750; }
        .layout { display: grid; grid-template-columns: 1.16fr 1fr; gap: 33px; align-items: start; }
        .lookup-label { display: block; margin-bottom: 12px; font-size: 21px; font-weight: 720; letter-spacing: -.035em; }
        .lookup { display: grid; grid-template-columns: minmax(0, 1fr) 76px; gap: 10px; }
        input, button { color: inherit; background: #fff; border: 2px solid #141414; border-radius: 4px; font: inherit; }
        button { min-height: 48px; cursor: pointer; touch-action: manipulation; font-weight: 700; }
        button:hover { background: #f4f4f4; }
        button:active { background: #dedede; }
        input { width: 100%; height: 60px; padding: 0 12px; text-align: center; font-size: 32px; letter-spacing: .12em; }
        input::placeholder { color: #656565; font-size: 20px; letter-spacing: 0; }
        input:focus-visible, button:focus-visible { outline: 3px solid #1464aa; outline-offset: 2px; }
        .keypad { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 9px; }
        .keypad button { min-height: clamp(60px, 15vh, 90px); padding: 0; font-size: 29px; font-variant-numeric: tabular-nums; }
        .keypad [data-digit="0"] { grid-column: 2; }
        .keypad #erase { font-size: 18px; }
        .result { margin-top: 18px; padding-top: 13px; border-top: 1px solid #bdbdbd; }
        .result h2 { margin: 0 0 7px; font-size: 23px; }
        .result p { margin: 0; }
        .facts { display: flex; justify-content: space-between; gap: 8px; align-items: baseline; font-size: 15px; }
        .facts strong { font-size: 25px; }
        .actions { display: grid; grid-template-columns: minmax(0, 1fr) 72px; gap: 9px; margin-top: 12px; }
        .actions button, .alternatives button { width: 100%; }
        .actions .primary { background: #141414; color: #fff; }
        .actions .primary:active { background: #444; }
        .alternatives { display: grid; gap: 7px; max-height: 113px; overflow: auto; }
        @media (max-width: 600px) {
            main { padding: 22px 15px; }
            h1 { font-size: 29px; }
            .layout { grid-template-columns: 1fr; gap: 18px; }
        }
    </style>
</head>
<body>
<main>
    <header>
        <h1>스마트 주차 정산</h1>
        <p class="connection" aria-live="polite">서버 연동 <span id="connection">확인 중</span></p>
    </header>
    <div class="layout">
        <section>
            <form method="post" action="/quote">
                <input type="hidden" name="csrf" value="{{ csrf }}">
                <label class="lookup-label" for="plate">차량 번호 4자리를 입력하십시오</label>
                <div class="lookup">
                    <input id="plate" name="plate" value="{{ entered }}" type="text" inputmode="none"
                           maxlength="4" pattern="[0-9]{4}" autocomplete="off" placeholder="차량번호" required>
                    <button type="submit">조회</button>
                </div>
            </form>
            {% if message or candidates or quote %}
            <div id="result" class="result">
                {% if message %}<p role="status">{{ message }}</p>{% endif %}
                {% if candidates %}
                <h2>차량을 선택하십시오</h2>
                <div class="alternatives">
                    {% for car in candidates %}
                    <form method="post" action="/quote">
                        <input type="hidden" name="csrf" value="{{ csrf }}">
                        <input type="hidden" name="plate" value="{{ car }}">
                        <button type="submit">{{ car }}</button>
                    </form>
                    {% endfor %}
                </div>
                {% endif %}
                {% if quote %}
                <h2>{{ quote.car_num }}</h2>
                <div class="facts">
                    <span>주차 시간 {{ quote.duration_min }}분</span>
                    <span>요금 <strong>{{ '{:,}'.format(quote.fee) }}원</strong></span>
                </div>
                <div class="actions">
                    <form method="post" action="/confirm">
                        <input type="hidden" name="csrf" value="{{ csrf }}">
                        <input type="hidden" name="token" value="{{ token }}">
                        <button type="submit" class="primary">카드 삽입</button>
                    </form>
                    <form method="post" action="/cancel">
                        <input type="hidden" name="csrf" value="{{ csrf }}">
                        <input type="hidden" name="token" value="{{ token }}">
                        <button type="submit">취소</button>
                    </form>
                </div>
                {% endif %}
            </div>
            {% endif %}
        </section>
        <div class="keypad" role="group" aria-label="차량 번호 숫자판">
            {% for digit in '1234567890' %}
            <button type="button" data-digit="{{ digit }}">{{ digit }}</button>
            {% endfor %}
            <button type="button" id="erase">지우기</button>
        </div>
    </div>
</main>
<script>
    const plate = document.getElementById('plate');
    const result = document.getElementById('result');
    const connection = document.getElementById('connection');

    function enter(value) {
        const digits = value.replace(/[^0-9]/g, '').slice(0, 4);
        plate.value = digits;
        if (result && digits !== plate.defaultValue) result.hidden = true;
    }

    plate.addEventListener('input', () => enter(plate.value));
    document.querySelectorAll('[data-digit]').forEach(button => {
        button.addEventListener('click', () => enter(plate.value + button.dataset.digit));
    });
    document.getElementById('erase').addEventListener('click', () => enter(plate.value.slice(0, -1)));

    async function checkConnection() {
        let connected = false;
        try {
            const response = await fetch('/api/connection', {cache: 'no-store'});
            connected = response.ok && (await response.json()).connected === true;
        } catch (error) {
            connected = false;
        }
        connection.textContent = connected ? '성공' : '실패';
        connection.classList.toggle('connected', connected);
        setTimeout(checkConnection, 3000);
    }
    checkConnection();
</script>
</body>
</html>'''


def create_app(config, backend, offline=False):
    app = Flask(__name__)
    app.secret_key = secrets.token_hex(32)
    app.config.update(MAX_CONTENT_LENGTH=8192, SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Strict')
    pending = {}
    lock = threading.RLock()

    def render(**kwargs):
        if 'csrf' not in session:
            session['csrf'] = secrets.token_urlsafe(24)
            session['owner'] = secrets.token_urlsafe(24)
        suffix = request.form.get('plate', '').strip()[-4:]
        entered = suffix if DIGITS.fullmatch(suffix) else ''
        return render_template_string(PAGE, csrf=session['csrf'], entered=entered, **kwargs)

    def verify_csrf():
        value = request.form.get('csrf', '')
        if not session.get('csrf') or not secrets.compare_digest(value, session['csrf']):
            abort(403)

    @app.get('/')
    def index():
        return render()

    @app.get('/api/connection')
    def connection_status():
        connected = not offline and backend.is_connected_to_node1()
        return jsonify(connected=connected), 200, {'Cache-Control': 'no-store'}

    @app.post('/quote')
    def quote():
        verify_csrf()
        plate = request.form.get('plate', '').strip()
        if not valid_plate(plate):
            return render(message='차량번호 형식을 확인해 주세요.'), 400
        with lock:
            for token, item in list(pending.items()):
                if item['until'] <= time.monotonic() or item['owner'] == session['owner']:
                    backend.cancel_request(item['request']['request_id'])
                    pending.pop(token)
            if len(pending) >= 32:
                return render(message='다른 정산이 진행 중입니다. 잠시 후 다시 조회해 주세요.'), 503
            req = new_request(config['node_id'], plate)
            reply = backend.quote(req)
            if reply is None or not valid_quote(reply, req['request_id']):
                return render(message='서버 응답을 확인하지 못했습니다. 정산되지 않았습니다.'), 503
            if reply['status'] == 'ambiguous':
                return render(candidates=reply.get('candidates', []))
            if reply['status'] != 'pending':
                messages = {'not_found': '현재 입차 중인 차량을 찾지 못했습니다.',
                            'already_paid': '이미 정산이 완료된 차량입니다.',
                            'error': '서버 조회 중 문제가 발생했습니다.'}
                return render(message=messages.get(reply['status'], '조회할 수 없습니다.'))
            token = secrets.token_urlsafe(24)
            pending[token] = {'owner': session['owner'], 'request': req,
                              'until': time.monotonic() + config.get('quote_ttl_seconds', 120)}
            return render(quote=reply, token=token)

    def take_quote():
        token = request.form.get('token', '')
        item = pending.get(token)
        if item is None or item['owner'] != session.get('owner'):
            return None
        pending.pop(token)
        if item['until'] <= time.monotonic():
            backend.cancel_request(item['request']['request_id'])
            return None
        return item['request']

    @app.post('/confirm')
    def confirm():
        verify_csrf()
        with lock:
            req = take_quote()
            if req is None:
                return render(message='조회가 만료되었거나 이미 처리되었습니다. 다시 조회해 주세요.'), 409
            result = backend.confirm(new_confirmation(config['node_id'], req['plate'], req['request_id']))
            if result is not None and valid_result(result, req['request_id']) and result['status'] == 'paid':
                return render(message='정산 완료')
            return render(message='정산 결과를 확인하지 못했습니다. 관리자에게 문의하십시오.'), 503

    @app.post('/cancel')
    def cancel():
        verify_csrf()
        with lock:
            req = take_quote()
            if req is not None:
                backend.cancel_request(req['request_id'])
        return render(message='정산을 취소했습니다.')

    return app
