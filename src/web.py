from datetime import datetime, timedelta, timezone
import logging
import re
import time

from jinja2 import Environment, PackageLoader, select_autoescape
from werkzeug.exceptions import HTTPException
from werkzeug.wrappers import Request, Response

from . import yandex_io
from .pipeline import tick, output_key
from .queue_db import entry, inbox

templates = Environment(loader=PackageLoader("src"), autoescape=select_autoescape(("html",)))
LABELS = {"new": "В очереди", "cut": "В обработке", "listen": "В обработке",
          "write": "В обработке", "ready": "Успешно завершено", "failed": "Ошибка"}
DETAILS = {"cut": "Извлечение аудио", "listen": "Распознавание речи", "write": "Подготовка PDF"}
MSK = timezone(timedelta(hours=3))


def date(ts):
    return datetime.fromtimestamp(ts, tz=MSK).strftime("%d.%m.%Y, %H:%M:%S")


def elapsed(row):
    seconds = max(0, int(row.get("finished", time.time()) - row["created"]))
    return f"{seconds // 60} мин {seconds % 60:02} с"


def page(code=200, **args):
    html = templates.get_template("home.html").render(
        date=date, elapsed=elapsed, labels=LABELS, details=DETAILS,
        valid=yandex_io.parse_share, **args)
    return Response(html, status=code, mimetype="text/html")


def route(req):
    if req.path == "/" and req.method == "GET":
        return page()
    if req.path == "/lectures" and req.method == "POST":
        title = req.form.get("title", "").strip()
        link = req.form.get("link", "").strip()
        if not title or not link:
            return page(400, title=title, link=link, alert="Заполните название лекции и ссылку на видео.")
        job = entry(title, link)
        if not inbox().replace(job):
            return page(503, alert="Не удалось добавить задачу. Повторите отправку.")
        return Response(status=303, headers={"Location": "/lectures#" + job["ticket"]})
    if req.path == "/lectures" and req.method == "GET":
        return page(items=list(inbox().history()))
    if req.path == "/download" and req.method == "GET":
        ticket = req.args.get("id", "")
        if re.fullmatch(r"[0-9]{16}-[0-9a-f]{12}", ticket):
            job = inbox().one(ticket)
            if job and job["phase"] == "ready":
                pdf = yandex_io.read(output_key(ticket))
                return Response(pdf, mimetype="application/pdf",
                                headers={"Content-Disposition": f'attachment; filename="folio-{ticket}.pdf"'})
    # This route is not exported by API Gateway. Only authenticated callers can invoke the container.
    if req.path == "/internal/tick" and req.method == "POST":
        tick(inbox())
        return Response(status=204)
    return Response("Страница или документ недоступны.", status=404, mimetype="text/plain")


@Request.application
def application(request):
    request.max_content_length = 96 * 1024
    try:
        response = route(request)
    except HTTPException as error:
        response = error.get_response()
    except Exception as error:
        logging.warning("route=%s error=%s", request.path, type(error).__name__)
        response = Response("Сервис временно недоступен. Повторите запрос позже.",
                            status=503, mimetype="text/plain")
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
    return response
