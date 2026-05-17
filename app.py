# -*- coding: utf-8 -*-
"""图书销售管理系统 - Flask + SQLite（中期实验）"""
import hashlib
import os
import sqlite3
from functools import wraps

from flask import (
    Flask,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("BOOKSTORE_SECRET", "dev-change-in-production")
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
app.config["DATABASE"] = os.path.join(BASE_DIR, "bookstore.db")


def md5_password(raw: str) -> str:
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(app.config["DATABASE"])
    db.row_factory = sqlite3.Row
    schema_path = os.path.join(BASE_DIR, "sql", "schema.sql")
    init_path = os.path.join(BASE_DIR, "sql", "init_data.sql")
    with open(schema_path, encoding="utf-8") as f:
        db.executescript(f.read())
    with open(init_path, encoding="utf-8") as f:
        db.executescript(f.read())
    db.commit()
    db.close()


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


def current_user():
    uid = session.get("user_id")
    if not uid:
        return None
    row = get_db().execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    return dict(row) if row else None


def require_super(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        u = current_user()
        if not u or u["role"] != "super_admin":
            flash("需要超级管理员权限。", "danger")
            return redirect(url_for("index"))
        return view(*args, **kwargs)

    return wrapped


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        if not username or not password:
            flash("请输入用户名和密码。", "warning")
            return render_template("login.html")
        h = md5_password(password)
        row = get_db().execute(
            "SELECT * FROM users WHERE username = ? AND password_md5 = ?",
            (username, h),
        ).fetchone()
        if not row:
            flash("用户名或密码错误。", "danger")
            return render_template("login.html")
        session["user_id"] = row["id"]
        session["username"] = row["username"]
        session["role"] = row["role"]
        nxt = request.args.get("next") or url_for("index")
        return redirect(nxt)
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("已退出登录。", "info")
    return redirect(url_for("login"))


@app.route("/")
@login_required
def index():
    u = current_user()
    db = get_db()
    book_count = db.execute("SELECT COUNT(*) AS c FROM books").fetchone()["c"]
    unpaid = db.execute(
        "SELECT COUNT(*) AS c FROM purchase_items WHERE status = 'unpaid'"
    ).fetchone()["c"]
    pending_receive = db.execute(
        "SELECT COUNT(*) AS c FROM purchase_items WHERE status = 'paid' AND received = 0"
    ).fetchone()["c"]
    return render_template(
        "index.html",
        user=u,
        book_count=book_count,
        unpaid_purchase=unpaid,
        pending_receive=pending_receive,
    )


# ---------- 用户管理 ----------
@app.route("/users")
@require_super
def users_list():
    rows = get_db().execute("SELECT id, username, role, created_at FROM users ORDER BY id").fetchall()
    return render_template("users_list.html", users=[dict(r) for r in rows])


@app.route("/users/new", methods=["GET", "POST"])
@require_super
def users_new():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        if not username or not password:
            flash("用户名与密码不能为空。", "warning")
            return render_template("users_new.html")
        try:
            get_db().execute(
                "INSERT INTO users (username, password_md5, role) VALUES (?, ?, 'admin')",
                (username, md5_password(password)),
            )
            get_db().commit()
            flash("已创建普通管理员。", "success")
            return redirect(url_for("users_list"))
        except sqlite3.IntegrityError:
            flash("用户名已存在。", "danger")
            return render_template("users_new.html")
    return render_template("users_new.html")


@app.route("/users/edit/<int:uid>", methods=["GET", "POST"])
@login_required
def users_edit(uid):
    u = current_user()
    if u["role"] != "super_admin" and u["id"] != uid:
        flash("只能修改自己的资料。", "danger")
        return redirect(url_for("index"))
    row = get_db().execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    if not row:
        flash("用户不存在。", "danger")
        return redirect(url_for("index"))
    target = dict(row)
    if request.method == "POST":
        new_pass = request.form.get("password") or ""
        if not new_pass:
            flash("新密码不能为空。", "warning")
            return render_template("users_edit.html", target=target)
        get_db().execute(
            "UPDATE users SET password_md5 = ? WHERE id = ?",
            (md5_password(new_pass), uid),
        )
        get_db().commit()
        flash("密码已更新。", "success")
        return redirect(url_for("users_edit", uid=uid))
    return render_template("users_edit.html", target=target)


# ---------- 库存与查询、修改 ----------
@app.route("/books")
@login_required
def books_list():
    rows = get_db().execute(
        "SELECT * FROM books ORDER BY id DESC"
    ).fetchall()
    return render_template("books_list.html", books=[dict(r) for r in rows])


@app.route("/books/query", methods=["GET", "POST"])
@login_required
def books_query():
    results = []
    if request.method == "POST":
        book_id = (request.form.get("book_id") or "").strip()
        isbn = (request.form.get("isbn") or "").strip()
        title = (request.form.get("title") or "").strip()
        author = (request.form.get("author") or "").strip()
        publisher = (request.form.get("publisher") or "").strip()
        sql = "SELECT * FROM books WHERE 1=1"
        params = []
        if book_id:
            sql += " AND (CAST(id AS TEXT) = ? OR book_code = ?)"
            params.extend([book_id, book_id])
        if isbn:
            sql += " AND isbn LIKE ?"
            params.append(f"%{isbn}%")
        if title:
            sql += " AND title LIKE ?"
            params.append(f"%{title}%")
        if author:
            sql += " AND author LIKE ?"
            params.append(f"%{author}%")
        if publisher:
            sql += " AND publisher LIKE ?"
            params.append(f"%{publisher}%")
        sql += " ORDER BY id DESC"
        rows = get_db().execute(sql, params).fetchall()
        results = [dict(r) for r in rows]
    return render_template("books_query.html", results=results)


@app.route("/books/<int:bid>/edit", methods=["GET", "POST"])
@login_required
def books_edit(bid):
    row = get_db().execute("SELECT * FROM books WHERE id = ?", (bid,)).fetchone()
    if not row:
        flash("图书不存在。", "danger")
        return redirect(url_for("books_list"))
    b = dict(row)
    if request.method == "POST":
        title = (request.form.get("title") or "").strip()
        author = (request.form.get("author") or "").strip()
        publisher = (request.form.get("publisher") or "").strip()
        try:
            retail = float(request.form.get("retail_price") or 0)
        except ValueError:
            flash("零售价格格式错误。", "warning")
            return render_template("books_edit.html", book=b)
        if retail < 0 or not title:
            flash("请填写有效的书名与价格。", "warning")
            return render_template("books_edit.html", book=b)
        get_db().execute(
            "UPDATE books SET title=?, author=?, publisher=?, retail_price=? WHERE id=?",
            (title, author, publisher, retail, bid),
        )
        get_db().commit()
        flash("图书信息已保存。", "success")
        return redirect(url_for("books_list"))
    return render_template("books_edit.html", book=b)


def _next_book_code(db):
    r = db.execute(
        "SELECT book_code FROM books ORDER BY id DESC LIMIT 1"
    ).fetchone()
    if not r:
        return "B00001"
    code = r["book_code"]
    if code.startswith("B") and code[1:].isdigit():
        n = int(code[1:]) + 1
        return f"B{n:05d}"
    return f"B{db.execute('SELECT COUNT(*) c FROM books').fetchone()['c'] + 1:05d}"


# ---------- 进货 ----------
@app.route("/purchase", methods=["GET"])
@login_required
def purchase_index():
    db = get_db()
    unpaid = db.execute(
        """SELECT p.*, b.book_code AS bc FROM purchase_items p
           LEFT JOIN books b ON p.book_id = b.id
           WHERE p.status = 'unpaid' ORDER BY p.id DESC"""
    ).fetchall()
    paid_pending = db.execute(
        """SELECT p.*, b.book_code AS bc FROM purchase_items p
           LEFT JOIN books b ON p.book_id = b.id
           WHERE p.status = 'paid' AND p.received = 0 ORDER BY p.id DESC"""
    ).fetchall()
    books = db.execute(
        "SELECT id, book_code, isbn, title, stock FROM books ORDER BY title"
    ).fetchall()
    return render_template(
        "purchase.html",
        unpaid=[dict(r) for r in unpaid],
        paid_pending=[dict(r) for r in paid_pending],
        books=[dict(r) for r in books],
    )


@app.route("/purchase/add", methods=["POST"])
@login_required
def purchase_add():
    db = get_db()
    mode = request.form.get("mode") or "existing"
    try:
        qty = int(request.form.get("quantity") or 0)
        pprice = float(request.form.get("purchase_price") or -1)
    except ValueError:
        flash("数量与进货价格式错误。", "warning")
        return redirect(url_for("purchase_index"))
    if qty <= 0 or pprice < 0:
        flash("数量与进货价须为有效正数。", "warning")
        return redirect(url_for("purchase_index"))

    if mode == "existing":
        bid = request.form.get("book_id")
        if not bid:
            flash("请选择库存中的图书。", "warning")
            return redirect(url_for("purchase_index"))
        b = db.execute("SELECT * FROM books WHERE id = ?", (bid,)).fetchone()
        if not b:
            flash("所选图书不存在。", "danger")
            return redirect(url_for("purchase_index"))
        db.execute(
            """INSERT INTO purchase_items
               (book_id, isbn, title, author, publisher, purchase_price, quantity, status)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'unpaid')""",
            (
                b["id"],
                b["isbn"],
                b["title"],
                b["author"],
                b["publisher"],
                pprice,
                qty,
            ),
        )
    else:
        isbn = (request.form.get("isbn") or "").strip()
        title = (request.form.get("title") or "").strip()
        author = (request.form.get("author") or "").strip()
        publisher = (request.form.get("publisher") or "").strip()
        if not all([isbn, title, author, publisher]):
            flash("新书进货请填写 ISBN、书名、作者、出版社。", "warning")
            return redirect(url_for("purchase_index"))
        db.execute(
            """INSERT INTO purchase_items
               (book_id, isbn, title, author, publisher, purchase_price, quantity, status)
               VALUES (NULL, ?, ?, ?, ?, ?, ?, 'unpaid')""",
            (isbn, title, author, publisher, pprice, qty),
        )
    db.commit()
    flash("已加入进货清单（未付款）。", "success")
    return redirect(url_for("purchase_index"))


@app.route("/purchase/pay/<int:pid>", methods=["POST"])
@login_required
def purchase_pay(pid):
    db = get_db()
    row = db.execute("SELECT * FROM purchase_items WHERE id = ?", (pid,)).fetchone()
    if not row or row["status"] != "unpaid":
        flash("只能对未付款记录付款。", "warning")
        return redirect(url_for("purchase_index"))
    amount = row["purchase_price"] * row["quantity"]
    db.execute("UPDATE purchase_items SET status = 'paid' WHERE id = ?", (pid,))
    db.execute(
        """INSERT INTO finance_records (kind, amount, description, ref_type, ref_id)
           VALUES ('expense', ?, ?, 'purchase', ?)""",
        (
            amount,
            f"进货付款：{row['title']}（ISBN {row['isbn']}）×{row['quantity']}，单价 {row['purchase_price']:.2f}",
            pid,
        ),
    )
    db.commit()
    flash("已付款，状态为已付款。", "success")
    return redirect(url_for("purchase_index"))


@app.route("/purchase/return/<int:pid>", methods=["POST"])
@login_required
def purchase_return(pid):
    db = get_db()
    row = db.execute("SELECT * FROM purchase_items WHERE id = ?", (pid,)).fetchone()
    if not row or row["status"] != "unpaid":
        flash("仅未付款记录可退货。", "warning")
        return redirect(url_for("purchase_index"))
    db.execute("UPDATE purchase_items SET status = 'returned' WHERE id = ?", (pid,))
    db.commit()
    flash("已退货。", "info")
    return redirect(url_for("purchase_index"))


@app.route("/purchase/receive/<int:pid>", methods=["POST"])
@login_required
def purchase_receive(pid):
    db = get_db()
    row = db.execute("SELECT * FROM purchase_items WHERE id = ?", (pid,)).fetchone()
    if not row or row["status"] != "paid" or row["received"]:
        flash("只能对已付款且未到货的进货执行入库。", "warning")
        return redirect(url_for("purchase_index"))
    try:
        retail = float(request.form.get("retail_price") or -1)
    except ValueError:
        flash("零售价格格式错误。", "warning")
        return redirect(url_for("purchase_index"))
    if retail < 0:
        flash("请填写零售价格（≥0）。", "warning")
        return redirect(url_for("purchase_index"))

    if row["book_id"] is not None:
        bid = row["book_id"]
        db.execute(
            "UPDATE books SET stock = stock + ?, retail_price = ? WHERE id = ?",
            (row["quantity"], retail, bid),
        )
    else:
        exists = db.execute(
            "SELECT id, stock FROM books WHERE isbn = ?", (row["isbn"],)
        ).fetchone()
        if exists:
            db.execute(
                "UPDATE books SET stock = stock + ?, retail_price = ? WHERE id = ?",
                (row["quantity"], retail, exists["id"]),
            )
            db.execute(
                "UPDATE purchase_items SET book_id = ? WHERE id = ?",
                (exists["id"], pid),
            )
        else:
            code = _next_book_code(db)
            db.execute(
                """INSERT INTO books (book_code, isbn, title, author, publisher, retail_price, stock)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    code,
                    row["isbn"],
                    row["title"],
                    row["author"],
                    row["publisher"],
                    retail,
                    row["quantity"],
                ),
            )
            new_id = db.execute("SELECT last_insert_rowid() AS i").fetchone()["i"]
            db.execute("UPDATE purchase_items SET book_id = ? WHERE id = ?", (new_id, pid))

    db.execute(
        "UPDATE purchase_items SET received = 1, retail_at_receive = ? WHERE id = ?",
        (retail, pid),
    )
    db.commit()
    flash("已入库，库存与零售价已更新。", "success")
    return redirect(url_for("purchase_index"))


# ---------- 销售 ----------
@app.route("/sales", methods=["GET", "POST"])
@login_required
def sales():
    db = get_db()
    if request.method == "POST":
        try:
            bid = int(request.form.get("book_id") or 0)
            qty = int(request.form.get("quantity") or 0)
        except ValueError:
            flash("请选择图书并填写数量。", "warning")
            return redirect(url_for("sales"))
        if bid <= 0 or qty <= 0:
            flash("请选择图书并填写有效数量。", "warning")
            return redirect(url_for("sales"))
        b = db.execute(
            "SELECT id, title, isbn, stock, retail_price FROM books WHERE id = ?",
            (bid,),
        ).fetchone()
        if not b:
            flash("图书不存在。", "danger")
            return redirect(url_for("sales"))
        if b["stock"] < qty:
            flash("库存不足。", "danger")
            return redirect(url_for("sales"))
        total = b["retail_price"] * qty
        uid = session["user_id"]
        db.execute(
            "UPDATE books SET stock = stock - ? WHERE id = ?",
            (qty, bid),
        )
        cur = db.execute(
            """INSERT INTO sales (user_id, book_id, quantity, unit_price, total_amount)
               VALUES (?, ?, ?, ?, ?)""",
            (uid, bid, qty, b["retail_price"], total),
        )
        sid = cur.lastrowid
        db.execute(
            """INSERT INTO finance_records (kind, amount, description, ref_type, ref_id)
               VALUES ('income', ?, ?, 'sale', ?)""",
            (
                total,
                f"图书零售：{b['title']}（ISBN {b['isbn']}）×{qty}，单价 {b['retail_price']:.2f}",
                sid,
            ),
        )
        db.commit()
        flash("销售成功，库存已扣减。", "success")
        return redirect(url_for("sales"))
    books = db.execute(
        "SELECT id, book_code, title, isbn, stock, retail_price FROM books WHERE stock > 0 ORDER BY title"
    ).fetchall()
    recent = db.execute(
        """SELECT s.*, b.title AS book_title FROM sales s
           JOIN books b ON s.book_id = b.id
           ORDER BY s.id DESC LIMIT 15"""
    ).fetchall()
    return render_template(
        "sales.html",
        books=[dict(r) for r in books],
        recent=[dict(r) for r in recent],
    )


# ---------- 财务账单 ----------
@app.route("/finance", methods=["GET", "POST"])
@login_required
def finance():
    income = []
    expense = []
    if request.method == "POST":
        start = (request.form.get("start") or "").strip()
        end = (request.form.get("end") or "").strip()
        sql_base = "SELECT * FROM finance_records WHERE 1=1"
        params = []
        if start:
            sql_base += " AND datetime(created_at) >= datetime(?)"
            params.append(start + " 00:00:00")
        if end:
            sql_base += " AND datetime(created_at) <= datetime(?)"
            params.append(end + " 23:59:59")
        sql_inc = sql_base + " AND kind = 'income' ORDER BY created_at DESC"
        sql_exp = sql_base + " AND kind = 'expense' ORDER BY created_at DESC"
        db = get_db()
        income = [dict(r) for r in db.execute(sql_inc, params).fetchall()]
        expense = [dict(r) for r in db.execute(sql_exp, params).fetchall()]
    return render_template("finance.html", income=income, expense=expense)


@app.cli.command("init-db")
def init_db_command():
    """flask --app app init-db"""
    init_db()
    print("Initialized database at", app.config["DATABASE"])


if __name__ == "__main__":
    if not os.path.isfile(app.config["DATABASE"]):
        init_db()
    app.run(debug=True, host="127.0.0.1", port=5000)
