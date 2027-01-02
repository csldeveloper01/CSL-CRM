ALTER TABLE leads
    ADD COLUMN IF NOT EXISTS student_referrer_id int REFERENCES leads ON DELETE SET NULL;

ALTER TABLE projects
    ADD COLUMN IF NOT EXISTS student_referral_bonus numeric(12,2) NOT NULL DEFAULT 0
    CHECK(student_referral_bonus>=0 AND student_referral_bonus<=total);

ALTER TABLE project_milestones
    DROP CONSTRAINT IF EXISTS project_milestones_status_check;
ALTER TABLE project_milestones
    ADD CONSTRAINT project_milestones_status_check
    CHECK(status IN('Due','Submitted','Received','Waived'));

CREATE TABLE IF NOT EXISTS student_referral_bonuses(
    id serial PRIMARY KEY,
    referred_lead_id int NOT NULL UNIQUE REFERENCES leads ON DELETE CASCADE,
    project_id int NOT NULL UNIQUE REFERENCES projects ON DELETE CASCADE,
    referrer_lead_id int NOT NULL REFERENCES leads ON DELETE CASCADE,
    amount numeric(12,2) NOT NULL CHECK(amount>0),
    awarded_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS student_referral_bonuses_referrer_awarded_idx
    ON student_referral_bonuses(referrer_lead_id,awarded_at DESC);
