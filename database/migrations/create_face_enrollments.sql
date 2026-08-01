-- Jalankan di SETIAP database tenant HRD, contoh: hrd_tenant_demo
-- Atau biarkan service auto-create saat enroll/verify pertama kali.

CREATE TABLE IF NOT EXISTS `face_enrollments` (
    `id` BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    `employee_id` BIGINT UNSIGNED NOT NULL,
    `label` VARCHAR(255) NOT NULL COMMENT 'Nama / label enrollment',
    `face_encoding` JSON NOT NULL COMMENT 'ArcFace 512-d embedding',
    `status` ENUM('active', 'inactive') NOT NULL DEFAULT 'active',
    `created_at` TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
    `updated_at` TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY `face_enrollments_employee_id_unique` (`employee_id`),
    INDEX `idx_face_enrollments_status` (`status`),
    CONSTRAINT `face_enrollments_employee_id_foreign`
        FOREIGN KEY (`employee_id`) REFERENCES `employees` (`id`)
        ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
COMMENT='Template wajah karyawan untuk absensi face recognition';
