-- 初始化数据：超级管理员（密码 MD5，明文见下方注释）
-- 默认: 用户名 admin / 密码 admin123
-- MD5('admin123') = 0192023a7bbd73250516f069df18b500

INSERT OR IGNORE INTO users (id, username, password_md5, role) VALUES
(1, 'admin', '0192023a7bbd73250516f069df18b500', 'super_admin');

-- 示例库存（可选用；依赖 book_code / isbn 唯一约束去重）
INSERT OR IGNORE INTO books (book_code, isbn, title, author, publisher, retail_price, stock) VALUES
('B00001', '9787111544937', '深入理解计算机系统（原书第3版）', 'Randal E. Bryant', '机械工业出版社', 139.00, 20),
('B00002', '9787111213826', '设计模式：可复用面向对象软件的基础', 'Gang of Four', '机械工业出版社', 45.00, 15);
