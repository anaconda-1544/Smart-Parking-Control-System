"""Browser kiosk: choose a vehicle, review a server quote, then confirm explicitly."""
from __future__ import annotations

import secrets
import threading
import time
from flask import Flask, abort, render_template_string, request, session
from domain import new_request, new_confirmation, valid_plate, valid_quote, valid_result

PAGE = '''<!doctype html><html lang="ko"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>스마트 주차 사전 정산</title>
<style>body{font:18px system-ui;max-width:760px;margin:40px auto;padding:20px;background:#f5f7fa;color:#172330}
section{background:white;padding:28px;border-radius:12px;margin:18px 0}input,button{font:inherit;padding:12px;margin:6px}
button{cursor:pointer}small{color:#526071}strong{font-size:26px}label{display:block}code{font-size:14px}</style>
<h1>스마트 주차 사전 정산</h1><p>차량을 조회한 뒤 요금을 확인하고 정산 버튼을 누르세요.</p>
<small>{{ '오프라인 시뮬레이션' if offline else 'Node 1 서버 연동' }} · 실제 금전 결제는 이루어지지 않습니다.</small>
<section><form method="post" action="/quote">
<input type="hidden" name="csrf" value="{{ csrf }}">
<label for="plate">차량번호 또는 끝 숫자 4자리</label>
<input id="plate" name="plate" maxlength="12" required autocomplete="off" placeholder="12가3456 또는 3456">
<button type="submit">조회</button></form></section>
{% if message %}<section role="status">{{ message }}</section>{% endif %}
{% if candidates %}<section><h2>차량을 선택하세요</h2>
{% for car in candidates %}<form method="post" action="/quote">
<input type="hidden" name="csrf" value="{{ csrf }}"><input type="hidden" name="plate" value="{{ car }}">
<button type="submit">{{ car }}</button></form>{% endfor %}</section>{% endif %}
{% if quote %}<section><h2>{{ quote.car_num }}</h2><p>입차 {{ quote.entry_time }} / 주차 {{ quote.duration_min }}분</p>
<p>정산 요금 <strong>{{ '{:,}'.format(quote.fee) }}원</strong></p>
<form method="post" action="/confirm"><input type="hidden" name="csrf" value="{{ csrf }}">
<input type="hidden" name="token" value="{{ token }}"><button type="submit">이 차량 정산하기</button></form>
<form method="post" action="/cancel"><input type="hidden" name="csrf" value="{{ csrf }}">
<input type="hidden" name="token" value="{{ token }}"><button type="submit">취소</button></form></section>{% endif %}
<p><small>정산 완료는 서버에서 확인된 경우에만 표시됩니다. 조회 결과가 불분명하면 관리자에게 문의하세요.</small></p>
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
        return render_template_string(PAGE, csrf=session['csrf'], offline=offline, **kwargs)

    def verify_csrf():
        value = request.form.get('csrf', '')
        if not session.get('csrf') or not secrets.compare_digest(value, session['csrf']):
            abort(403)

    @app.get('/')
    def index():
        return render()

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
                return render(candidates=reply.get('candidates', []), message='같은 끝 번호의 차량이 여러 대입니다.')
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
                return render(message='정산 완료: 서버에서 처리 결과를 확인했습니다.')
            return render(message='정산 결과를 확인하지 못했습니다. 중복 결제를 시도하지 말고 관리자에게 확인해 주세요.'), 503

    @app.post('/cancel')
    def cancel():
        verify_csrf()
        with lock:
            req = take_quote()
            if req is not None:
                backend.cancel_request(req['request_id'])
        return render(message='취소되었습니다. 정산 완료 메시지를 보내지 않았습니다.')

    return app
