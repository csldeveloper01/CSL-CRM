ALTER TABLE users ADD COLUMN IF NOT EXISTS designation text;

CREATE TABLE IF NOT EXISTS employee_feedback(
    id serial PRIMARY KEY,
    employee_id int NOT NULL REFERENCES users,
    manager_id int NOT NULL REFERENCES users,
    message text NOT NULL CHECK(length(trim(message)) BETWEEN 1 AND 2000),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS employee_feedback_employee_created_idx
    ON employee_feedback(employee_id,created_at DESC);
