
CREATE TABLE IF NOT EXISTS units (
    id INT AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(120) NOT NULL UNIQUE,
    city VARCHAR(60) NOT NULL
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS accounts (
    id INT AUTO_INCREMENT PRIMARY KEY,
    username VARCHAR(40) NOT NULL UNIQUE,
    password VARCHAR(200) NOT NULL,
    name VARCHAR(80) NOT NULL,
    role ENUM('user','unit','admin') NOT NULL,
    unit_id INT,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    FOREIGN KEY(unit_id) REFERENCES units(id),
    CHECK ((role = 'unit') = (unit_id IS NOT NULL))
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS sessions (
    id CHAR(64) PRIMARY KEY,
    account_id INT NOT NULL,
    expires BIGINT NOT NULL,
    FOREIGN KEY(account_id) REFERENCES accounts(id) ON DELETE CASCADE,
    INDEX ix_sessions_expires(expires)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS laboratories (
    id INT AUTO_INCREMENT PRIMARY KEY,
    unit_id INT NOT NULL,
    name VARCHAR(120) NOT NULL,
    FOREIGN KEY(unit_id) REFERENCES units(id),
    UNIQUE(unit_id,name)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS categories (
    id INT AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(60) NOT NULL UNIQUE,
    icon VARCHAR(30) NOT NULL
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS equipment (
    id INT AUTO_INCREMENT PRIMARY KEY,
    lab_id INT NOT NULL,
    code VARCHAR(40) NOT NULL UNIQUE,
    FOREIGN KEY(lab_id) REFERENCES laboratories(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS equipment_versions (
    id INT AUTO_INCREMENT PRIMARY KEY,
    equipment_id INT NOT NULL,
    name VARCHAR(120) NOT NULL,
    category_id INT NOT NULL,
    model VARCHAR(100) NOT NULL,
    address VARCHAR(200) NOT NULL,
    latitude DECIMAL(9,6) NOT NULL CHECK(latitude BETWEEN -90 AND 90),
    longitude DECIMAL(9,6) NOT NULL CHECK(longitude BETWEEN -180 AND 180),
    description VARCHAR(1500) NOT NULL,
    service VARCHAR(1000) NOT NULL,
    contact VARCHAR(120) NOT NULL,
    weekdays TINYINT NOT NULL CHECK(weekdays BETWEEN 1 AND 127),
    opens CHAR(5) NOT NULL,
    closes CHAR(5) NOT NULL,
    status ENUM('pending','published','rejected','superseded') NOT NULL,
    submitted_by INT NOT NULL,
    submitted_at CHAR(16) NOT NULL,
    reviewer_id INT,
    reviewed_at CHAR(16),
    reason VARCHAR(500),
    published_key INT GENERATED ALWAYS AS (IF(status='published',equipment_id,NULL)) STORED UNIQUE,
    pending_key INT GENERATED ALWAYS AS (IF(status='pending',equipment_id,NULL)) STORED UNIQUE,
    FOREIGN KEY(equipment_id) REFERENCES equipment(id),
    FOREIGN KEY(category_id) REFERENCES categories(id),
    FOREIGN KEY(submitted_by) REFERENCES accounts(id),
    FOREIGN KEY(reviewer_id) REFERENCES accounts(id),
    CHECK(closes > opens),
    INDEX ix_equipment_catalog(status,category_id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS bookings (
    id INT AUTO_INCREMENT PRIMARY KEY,
    equipment_id INT NOT NULL,
    user_id INT NOT NULL,
    starts CHAR(16) NOT NULL,
    ends CHAR(16) NOT NULL,
    purpose VARCHAR(600) NOT NULL,
    status ENUM('pending','approved','rejected','completed','cancelled') NOT NULL,
    reason VARCHAR(500),
    created_at CHAR(16) NOT NULL,
    FOREIGN KEY(equipment_id) REFERENCES equipment(id),
    FOREIGN KEY(user_id) REFERENCES accounts(id),
    CHECK(ends > starts),
    INDEX ix_bookings_calendar(equipment_id,status,starts,ends),
    INDEX ix_bookings_user(user_id,starts)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS booking_events (
    id INT AUTO_INCREMENT PRIMARY KEY,
    booking_id INT NOT NULL,
    actor_id INT NOT NULL,
    status VARCHAR(20) NOT NULL,
    note VARCHAR(500),
    at CHAR(16) NOT NULL,
    FOREIGN KEY(booking_id) REFERENCES bookings(id),
    FOREIGN KEY(actor_id) REFERENCES accounts(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS maintenance_windows (
    id INT AUTO_INCREMENT PRIMARY KEY,
    equipment_id INT NOT NULL,
    starts CHAR(16) NOT NULL,
    ends CHAR(16) NOT NULL,
    reason VARCHAR(500) NOT NULL,
    created_by INT NOT NULL,
    created_at CHAR(16) NOT NULL,
    cancelled_by INT,
    cancelled_at CHAR(16),
    FOREIGN KEY(equipment_id) REFERENCES equipment(id),
    FOREIGN KEY(created_by) REFERENCES accounts(id),
    FOREIGN KEY(cancelled_by) REFERENCES accounts(id),
    CHECK(ends > starts),
    INDEX ix_maintenance_calendar(equipment_id,cancelled_at,starts,ends)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS reviews (
    booking_id INT PRIMARY KEY,
    rating TINYINT NOT NULL CHECK(rating BETWEEN 1 AND 5),
    comment VARCHAR(800) NOT NULL,
    at CHAR(16) NOT NULL,
    FOREIGN KEY(booking_id) REFERENCES bookings(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS announcements (
    id INT AUTO_INCREMENT PRIMARY KEY,
    title VARCHAR(120) NOT NULL,
    body TEXT NOT NULL,
    source ENUM('local','national') NOT NULL,
    publisher_id INT NOT NULL,
    created_at CHAR(16) NOT NULL,
    FOREIGN KEY(publisher_id) REFERENCES accounts(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS suggestions (
    id INT AUTO_INCREMENT PRIMARY KEY,
    author_id INT NOT NULL,
    destination ENUM('local','national') NOT NULL,
    subject VARCHAR(120) NOT NULL,
    body TEXT NOT NULL,
    created_at CHAR(16) NOT NULL,
    reply VARCHAR(1000),
    handled_by INT,
    handled_at CHAR(16),
    forwarded_at CHAR(16),
    forwarding_note VARCHAR(500),
    FOREIGN KEY(author_id) REFERENCES accounts(id),
    FOREIGN KEY(handled_by) REFERENCES accounts(id)
) ENGINE=InnoDB;

CREATE OR REPLACE VIEW published_equipment AS
SELECT v.id, v.equipment_id, v.name, v.category_id, v.model, v.address, v.latitude, v.longitude,
       v.description, v.service, v.contact, v.weekdays, v.opens, v.closes, e.code,
       l.id AS lab_id, l.name AS lab, u.id AS unit_id, u.name AS unit, u.city, c.name AS category, c.icon
FROM equipment_versions v
JOIN equipment e ON e.id = v.equipment_id
JOIN laboratories l ON l.id = e.lab_id
JOIN units u ON u.id = l.unit_id
JOIN categories c ON c.id = v.category_id
WHERE v.status = 'published';
