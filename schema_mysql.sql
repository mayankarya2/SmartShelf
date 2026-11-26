-- SmartShelf schema for MYSQL (generated from db.py)
CREATE TABLE users (
        id INT PRIMARY KEY AUTO_INCREMENT,
        username VARCHAR(40) NOT NULL UNIQUE,
        password_hash VARCHAR(255) NOT NULL,
        role VARCHAR(12) NOT NULL DEFAULT 'member',
        is_active INTEGER NOT NULL DEFAULT 1,
        created_at VARCHAR(19) NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE categories (
        id INT PRIMARY KEY AUTO_INCREMENT,
        name VARCHAR(60) NOT NULL UNIQUE,
        prefix VARCHAR(4) NOT NULL,
        color VARCHAR(9) NOT NULL DEFAULT '#5B3DF5'
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE members (
        id INT PRIMARY KEY AUTO_INCREMENT,
        user_id INTEGER NOT NULL UNIQUE,
        full_name VARCHAR(100) NOT NULL,
        email VARCHAR(120) UNIQUE,
        phone VARCHAR(20),
        enrollment_no VARCHAR(30) UNIQUE,
        department VARCHAR(80) DEFAULT '',
        year_of_study VARCHAR(20) DEFAULT '',
        interests VARCHAR(200) NOT NULL DEFAULT '',
        monthly_goal INTEGER NOT NULL DEFAULT 2,
        join_date VARCHAR(10) NOT NULL,
        status VARCHAR(12) NOT NULL DEFAULT 'active',
        FOREIGN KEY (user_id) REFERENCES users(id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE books (
        id INT PRIMARY KEY AUTO_INCREMENT,
        isbn VARCHAR(13) NOT NULL UNIQUE,
        title VARCHAR(200) NOT NULL,
        author VARCHAR(150) NOT NULL,
        publisher VARCHAR(120) DEFAULT '',
        pub_year INTEGER,
        language VARCHAR(30) DEFAULT 'English',
        pages INTEGER,
        description TEXT,
        category_id INTEGER NOT NULL,
        total_copies INTEGER NOT NULL DEFAULT 1,
        available_copies INTEGER NOT NULL DEFAULT 1,
        shelf_location VARCHAR(20) DEFAULT '',
        cover_url VARCHAR(400) DEFAULT '',
        added_on VARCHAR(19) NOT NULL,
        CHECK (total_copies >= 0),
        CHECK (available_copies >= 0 AND available_copies <= total_copies),
        FOREIGN KEY (category_id) REFERENCES categories(id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE issues (
        id INT PRIMARY KEY AUTO_INCREMENT,
        book_id INTEGER NOT NULL,
        member_id INTEGER NOT NULL,
        status VARCHAR(12) NOT NULL,
        requested_at VARCHAR(19),
        pickup_code VARCHAR(12),
        hold_until VARCHAR(19),
        issue_date VARCHAR(10),
        due_date VARCHAR(10),
        return_date VARCHAR(10),
        renew_count INTEGER NOT NULL DEFAULT 0,
        reminded INTEGER NOT NULL DEFAULT 0,
        issued_by INTEGER,
        created_at VARCHAR(19) NOT NULL,
        FOREIGN KEY (book_id) REFERENCES books(id),
        FOREIGN KEY (member_id) REFERENCES members(id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE fines (
        id INT PRIMARY KEY AUTO_INCREMENT,
        issue_id INTEGER NOT NULL UNIQUE,
        member_id INTEGER NOT NULL,
        amount INTEGER NOT NULL,
        paid INTEGER NOT NULL DEFAULT 0,
        waived INTEGER NOT NULL DEFAULT 0,
        created_at VARCHAR(19) NOT NULL,
        paid_on VARCHAR(19),
        FOREIGN KEY (issue_id) REFERENCES issues(id),
        FOREIGN KEY (member_id) REFERENCES members(id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE reservations (
        id INT PRIMARY KEY AUTO_INCREMENT,
        book_id INTEGER NOT NULL,
        member_id INTEGER NOT NULL,
        status VARCHAR(12) NOT NULL DEFAULT 'waiting',
        created_at VARCHAR(19) NOT NULL,
        FOREIGN KEY (book_id) REFERENCES books(id),
        FOREIGN KEY (member_id) REFERENCES members(id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE wishlist (
        member_id INTEGER NOT NULL,
        book_id INTEGER NOT NULL,
        created_at VARCHAR(19) NOT NULL,
        PRIMARY KEY (member_id, book_id),
        FOREIGN KEY (member_id) REFERENCES members(id),
        FOREIGN KEY (book_id) REFERENCES books(id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE reviews (
        id INT PRIMARY KEY AUTO_INCREMENT,
        book_id INTEGER NOT NULL,
        member_id INTEGER NOT NULL,
        rating INTEGER NOT NULL,
        body VARCHAR(1000) DEFAULT '',
        created_at VARCHAR(19) NOT NULL,
        CHECK (rating >= 1 AND rating <= 5),
        UNIQUE (book_id, member_id),
        FOREIGN KEY (book_id) REFERENCES books(id),
        FOREIGN KEY (member_id) REFERENCES members(id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE notifications (
        id INT PRIMARY KEY AUTO_INCREMENT,
        user_id INTEGER NOT NULL,
        kind VARCHAR(20) NOT NULL DEFAULT 'info',
        title VARCHAR(150) NOT NULL,
        body VARCHAR(400) DEFAULT '',
        link VARCHAR(200) DEFAULT '',
        is_read INTEGER NOT NULL DEFAULT 0,
        created_at VARCHAR(19) NOT NULL,
        FOREIGN KEY (user_id) REFERENCES users(id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE announcements (
        id INT PRIMARY KEY AUTO_INCREMENT,
        title VARCHAR(150) NOT NULL,
        body VARCHAR(1000) NOT NULL,
        created_by INTEGER,
        created_at VARCHAR(19) NOT NULL,
        is_active INTEGER NOT NULL DEFAULT 1
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE suggestions (
        id INT PRIMARY KEY AUTO_INCREMENT,
        member_id INTEGER NOT NULL,
        title VARCHAR(200) NOT NULL,
        author VARCHAR(150) DEFAULT '',
        reason VARCHAR(500) DEFAULT '',
        status VARCHAR(12) NOT NULL DEFAULT 'pending',
        created_at VARCHAR(19) NOT NULL,
        FOREIGN KEY (member_id) REFERENCES members(id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE login_attempts (
        id INT PRIMARY KEY AUTO_INCREMENT,
        username VARCHAR(40) NOT NULL,
        ip VARCHAR(45) NOT NULL,
        attempted_at VARCHAR(19) NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE audit_log (
        id INT PRIMARY KEY AUTO_INCREMENT,
        user_id INTEGER,
        action VARCHAR(40) NOT NULL,
        detail VARCHAR(300) DEFAULT '',
        created_at VARCHAR(19) NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE settings (
        skey VARCHAR(40) PRIMARY KEY,
        svalue VARCHAR(200) NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE INDEX idx_books_title ON books (title);

CREATE INDEX idx_books_author ON books (author);

CREATE INDEX idx_books_category ON books (category_id);

CREATE INDEX idx_issues_member_status ON issues (member_id, status);

CREATE INDEX idx_issues_book_status ON issues (book_id, status);

CREATE INDEX idx_issues_status_due ON issues (status, due_date);

CREATE INDEX idx_issues_issue_date ON issues (issue_date);

CREATE UNIQUE INDEX uq_issues_pickup ON issues (pickup_code);

CREATE INDEX idx_fines_member_paid ON fines (member_id, paid);

CREATE INDEX idx_resv_book_status ON reservations (book_id, status);

CREATE INDEX idx_resv_member_status ON reservations (member_id, status);

CREATE INDEX idx_notif_user_read ON notifications (user_id, is_read);

CREATE INDEX idx_reviews_book ON reviews (book_id);

CREATE INDEX idx_attempts ON login_attempts (username, ip, attempted_at);

CREATE INDEX idx_audit_created ON audit_log (created_at);
