CREATE DATABASE IF NOT EXISTS verilens CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE verilens;

CREATE TABLE IF NOT EXISTS submissions (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    title VARCHAR(180) NOT NULL,
    input_type ENUM('text', 'social', 'url', 'screenshot', 'pdf') NOT NULL DEFAULT 'text',
    original_url TEXT NULL,
    original_text MEDIUMTEXT NOT NULL,
    approved_text MEDIUMTEXT NOT NULL,
    report_state VARCHAR(60) NOT NULL DEFAULT 'Analysis Incomplete',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS claims (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    submission_id BIGINT UNSIGNED NOT NULL,
    claim_text TEXT NOT NULL,
    source_sentence TEXT NOT NULL,
    claim_type VARCHAR(60) NOT NULL,
    assessment VARCHAR(60) NOT NULL DEFAULT 'Insufficient Evidence',
    explanation TEXT NOT NULL,
    position_index INT UNSIGNED NOT NULL DEFAULT 0,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_claim_submission FOREIGN KEY (submission_id)
        REFERENCES submissions(id) ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS communication_analyses (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    submission_id BIGINT UNSIGNED NOT NULL UNIQUE,
    main_message TEXT NOT NULL,
    writing_style VARCHAR(80) NOT NULL,
    tone_json JSON NOT NULL,
    indicators_json JSON NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_communication_submission FOREIGN KEY (submission_id)
        REFERENCES submissions(id) ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS evidence (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    claim_id BIGINT UNSIGNED NOT NULL,
    provider VARCHAR(120) NOT NULL DEFAULT 'Unknown',
    source_type VARCHAR(80) NOT NULL DEFAULT 'Context',
    source_title VARCHAR(255) NOT NULL,
    source_url TEXT NOT NULL,
    publisher VARCHAR(180) NULL,
    evidence_passage TEXT NOT NULL,
    relationship ENUM('supports', 'contradicts', 'context') NOT NULL,
    external_rating VARCHAR(160) NULL,
    published_at VARCHAR(40) NULL,
    caveat TEXT NULL,
    source_quality TINYINT UNSIGNED NOT NULL DEFAULT 50,
    directness VARCHAR(40) NOT NULL DEFAULT 'Background context',
    relevance_score TINYINT UNSIGNED NOT NULL DEFAULT 0,
    relevance_method VARCHAR(120) NOT NULL DEFAULT 'Transparent rules',
    relevance_model_version VARCHAR(120) NULL,
    verification_gate VARCHAR(255) NULL,
    corroborated_by_json JSON NULL,
    retrieved_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_evidence_claim FOREIGN KEY (claim_id)
        REFERENCES claims(id) ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS detailed_analyses (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    submission_id BIGINT UNSIGNED NOT NULL UNIQUE,
    scanner_version VARCHAR(30) NOT NULL,
    analysis_json JSON NOT NULL,
    extraction_json JSON NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_detailed_submission FOREIGN KEY (submission_id)
        REFERENCES submissions(id) ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS claim_annotations (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    submission_id BIGINT UNSIGNED NOT NULL,
    sentence_index INT UNSIGNED NOT NULL,
    sentence_text TEXT NOT NULL,
    label ENUM('factual', 'opinion', 'prediction', 'interpretation', 'non_claim') NOT NULL,
    language VARCHAR(20) NOT NULL DEFAULT 'und',
    reviewer_notes TEXT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uq_claim_annotation_sentence (submission_id, sentence_index),
    CONSTRAINT fk_claim_annotation_submission FOREIGN KEY (submission_id)
        REFERENCES submissions(id) ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS evidence_annotations (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    evidence_id BIGINT UNSIGNED NOT NULL UNIQUE,
    relevant BOOLEAN NOT NULL,
    language VARCHAR(20) NOT NULL DEFAULT 'und',
    reviewer_notes TEXT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT fk_evidence_annotation_evidence FOREIGN KEY (evidence_id)
        REFERENCES evidence(id) ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS trust_reviews (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    submission_id BIGINT UNSIGNED NOT NULL UNIQUE,
    target_score TINYINT UNSIGNED NOT NULL,
    source_transparency DECIMAL(5,4) NOT NULL,
    evidence_coverage DECIMAL(5,4) NOT NULL,
    source_quality DECIMAL(5,4) NOT NULL,
    independent_leads DECIMAL(5,4) NOT NULL,
    sourcing_discipline DECIMAL(5,4) NOT NULL,
    direct_support_rate DECIMAL(5,4) NOT NULL,
    direct_conflict_rate DECIMAL(5,4) NOT NULL,
    reviewer_notes TEXT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT fk_trust_review_submission FOREIGN KEY (submission_id)
        REFERENCES submissions(id) ON DELETE CASCADE
) ENGINE=InnoDB;
