CREATE DATABASE IF NOT EXISTS intelligent_resume_screening CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE intelligent_resume_screening;
-- Tables are created automatically by app.py on first startup.

-- Existing installations are migrated automatically by app.py.
-- applications.resume_analysis stores the weighted resume screening breakdown.

-- Recruiter company profile fields (safe to run on an existing database).
ALTER TABLE users
  ADD COLUMN IF NOT EXISTS company_website VARCHAR(255) NULL,
  ADD COLUMN IF NOT EXISTS industry VARCHAR(120) NULL,
  ADD COLUMN IF NOT EXISTS company_size VARCHAR(40) NULL,
  ADD COLUMN IF NOT EXISTS company_location VARCHAR(180) NULL,
  ADD COLUMN IF NOT EXISTS designation VARCHAR(120) NULL;
