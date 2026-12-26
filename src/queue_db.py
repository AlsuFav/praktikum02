"""YDB is both the persistent inbox and the history. No dual writes."""
import json
import os
import re
import secrets
import time
from functools import lru_cache

import ydb
import ydb.iam


def entry(title, link):
    now = time.time()
    ticket = f"{int(now * 1_000_000):016d}-{secrets.token_hex(6)}"
    return dict(ticket=ticket, title=title, link=link, created=now, phase="new",
                wake=0, version=0, failures=0, operations=[], error="")


class Inbox:
    def __init__(self):
        name = os.environ["INBOX_NAME"]
        if not re.fullmatch(r"[a-z0-9-]+", name):
            raise ValueError("Invalid table name")
        self.table = f"`{name}`"
        self.driver = ydb.Driver(connection_string=os.environ["YDB_URL"],
                                 credentials=ydb.iam.MetadataUrlCredentials())
        self.driver.wait(timeout=10)
        self.pool = ydb.SessionPool(self.driver, size=12)

    def call(self, operation):
        return self.pool.retry_operation_sync(operation, ydb.RetrySettings(max_retries=3))

    def select(self, condition, parameters):
        sql = " ".join(f"DECLARE {k} AS {'Int64' if isinstance(v,int) else 'Utf8'};"
                       for k, v in parameters.items())
        sql += f" SELECT payload FROM {self.table} {condition};"

        def run(session):
            query = session.prepare(sql)
            rows = session.transaction().execute(query, parameters, commit_tx=True)[0].rows
            return [json.loads(row.payload) for row in rows]
        return self.call(run)

    def one(self, key):
        rows = self.select("WHERE ticket = $key", {"$key": key})
        return rows[0] if rows else None

    def history(self):
        before = "~"
        while True:
            page = self.select("WHERE ticket < $before ORDER BY ticket DESC LIMIT 50",
                               {"$before": before})
            if not page:
                return
            yield from page
            before = page[-1]["ticket"]

    def available(self, now):
        return self.select("WHERE wake_at <= $now ORDER BY wake_at, ticket LIMIT 40",
                           {"$now": int(now)})

    def replace(self, row, expected=None):
        """Check the version and write the row within one serializable transaction."""
        key = {"$key": row["ticket"]}
        params = dict(key, **{"$at": int(row["wake"]), "$data": json.dumps(row, ensure_ascii=False)})

        def run(session):
            read = session.prepare("DECLARE $key AS Utf8; SELECT payload FROM " +
                                   self.table + " WHERE ticket = $key;")
            write = session.prepare(
                "DECLARE $key AS Utf8; DECLARE $at AS Int64; DECLARE $data AS Utf8; "
                f"UPSERT INTO {self.table} (ticket, wake_at, payload) VALUES ($key, $at, $data);")
            tx = session.transaction(ydb.SerializableReadWrite())
            found = tx.execute(read, key)[0].rows
            current = json.loads(found[0].payload) if found else None
            version = current["version"] if current is not None else None
            if version != expected:
                tx.rollback()
                return current == row
            tx.execute(write, params, commit_tx=True)
            return True

        return self.call(run)


@lru_cache(maxsize=1)
def inbox():
    return Inbox()
