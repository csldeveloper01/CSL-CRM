CREATE TABLE users(id serial PRIMARY KEY,name text NOT NULL,username text UNIQUE NOT NULL,password text NOT NULL,
 role text NOT NULL CHECK(role IN('management','employee')),designation text,daily_target int DEFAULT 100,email text,token_version int NOT NULL DEFAULT 0,
 active bool DEFAULT true,approval_status text NOT NULL DEFAULT 'approved' CHECK(approval_status IN('pending','approved','denied')),
 must_change_password bool NOT NULL DEFAULT false,created_at timestamptz DEFAULT now());
CREATE TABLE leads(id serial PRIMARY KEY,name text NOT NULL,phone varchar(10) UNIQUE NOT NULL,email text,college text,department text,academic_year text,
 interest text,source text,assigned_to int REFERENCES users,referred_by int REFERENCES users,
 student_referrer_id int REFERENCES leads ON DELETE SET NULL,notes text,last_contacted timestamptz,next_followup date,created_at timestamptz DEFAULT now(),
 status text DEFAULT 'New' CHECK(status IN('New','Not Contacted','Contacted','Interested','Follow-up Required','Not Interested','Converted')));
CREATE TABLE calls(id serial PRIMARY KEY,lead_id int NOT NULL REFERENCES leads,user_id int NOT NULL REFERENCES users,called_at timestamptz DEFAULT now(),
 source text CHECK(source IN('Office Phone','CSL SIM','Personal SIM Backup')),duration_sec int DEFAULT 0 CHECK(duration_sec>=0),followup_date date,notes text,
 verification text DEFAULT 'Self-Reported',outcome text CHECK(outcome IN('Answered','Not Answered','Busy','Switched Off','Call Back Requested','Interested','Not Interested')));
CREATE TABLE projects(id serial PRIMARY KEY,lead_id int UNIQUE NOT NULL REFERENCES leads,submitted_by int NOT NULL REFERENCES users,title text NOT NULL,
 category text,team_size int CHECK(team_size>0),team_members text,total numeric(12,2) CHECK(total>0),
 student_referral_bonus numeric(12,2) NOT NULL DEFAULT 0 CHECK(student_referral_bonus>=0 AND student_referral_bonus<=total),
 advance numeric(12,2) CHECK(advance>=0 AND advance<=total),
 converted_by int REFERENCES users,developer_id int REFERENCES users,content_writer_id int REFERENCES users,
 project_status text NOT NULL DEFAULT 'Converted' CHECK(project_status IN('Converted','Started','Content Writing','Development','Testing','Final Demonstration','Completed','On Hold')),
 github_url text,approval text DEFAULT 'Pending',reviewed_by int REFERENCES users,reviewed_at timestamptz,created_at timestamptz DEFAULT now());
CREATE TABLE project_milestones(id serial PRIMARY KEY,project_id int NOT NULL REFERENCES projects ON DELETE CASCADE,
 ordinal int NOT NULL CHECK(ordinal BETWEEN 1 AND 4),name text NOT NULL,amount numeric(12,2) NOT NULL CHECK(amount>=0),
 status text NOT NULL DEFAULT 'Due' CHECK(status IN('Due','Submitted','Received','Waived')),UNIQUE(project_id,ordinal));
CREATE TABLE referral_bonuses(id serial PRIMARY KEY,lead_id int NOT NULL UNIQUE REFERENCES leads ON DELETE CASCADE,
 project_id int NOT NULL UNIQUE REFERENCES projects ON DELETE CASCADE,employee_id int NOT NULL REFERENCES users,
 amount numeric(12,2) NOT NULL CHECK(amount>0),awarded_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX referral_bonuses_employee_awarded_idx ON referral_bonuses(employee_id,awarded_at DESC);
CREATE TABLE student_referral_bonuses(id serial PRIMARY KEY,referred_lead_id int NOT NULL UNIQUE REFERENCES leads ON DELETE CASCADE,
 project_id int NOT NULL UNIQUE REFERENCES projects ON DELETE CASCADE,
 referrer_lead_id int NOT NULL REFERENCES leads ON DELETE CASCADE,
 amount numeric(12,2) NOT NULL CHECK(amount>0),awarded_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX student_referral_bonuses_referrer_awarded_idx ON student_referral_bonuses(referrer_lead_id,awarded_at DESC);
CREATE TABLE payments(id serial PRIMARY KEY,project_id int NOT NULL REFERENCES projects,milestone_id int REFERENCES project_milestones,
 paid_on date NOT NULL,amount numeric(12,2) CHECK(amount>0),
 mode text,reference text,submitted_by int REFERENCES users,status text DEFAULT 'Pending',verified_by int REFERENCES users,remarks text,evidence_path text);
CREATE UNIQUE INDEX ON payments(lower(reference)) WHERE status<>'Rejected' AND reference<>'';
CREATE UNIQUE INDEX payments_milestone_active_idx ON payments(milestone_id) WHERE milestone_id IS NOT NULL AND status IN('Pending','Verified');
CREATE TABLE audit_logs(id serial PRIMARY KEY,user_id int REFERENCES users,action text,old jsonb,new jsonb,at timestamptz DEFAULT now());
CREATE TABLE employee_feedback(id serial PRIMARY KEY,employee_id int NOT NULL REFERENCES users,
 manager_id int NOT NULL REFERENCES users,message text NOT NULL CHECK(length(trim(message)) BETWEEN 1 AND 2000),
 created_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX employee_feedback_employee_created_idx ON employee_feedback(employee_id,created_at DESC);
CREATE TABLE notifications(id serial PRIMARY KEY,recipient_id int NOT NULL REFERENCES users,
 project_id int REFERENCES projects ON DELETE CASCADE,message text NOT NULL,created_at timestamptz NOT NULL DEFAULT now(),read_at timestamptz);
CREATE INDEX notifications_unread_idx ON notifications(recipient_id,created_at) WHERE read_at IS NULL;
CREATE TABLE password_reset_tokens(token_hash text PRIMARY KEY,user_id int NOT NULL REFERENCES users,expires_at timestamptz NOT NULL,
 used_at timestamptz,created_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX ON leads(assigned_to);CREATE INDEX ON calls(user_id,called_at);
CREATE TABLE IF NOT EXISTS attendance(id serial PRIMARY KEY,user_id int NOT NULL REFERENCES users,work_date date NOT NULL DEFAULT current_date,
 login_at timestamptz,logout_at timestamptz,UNIQUE(user_id,work_date));
CREATE TABLE IF NOT EXISTS attendance_sessions(id serial PRIMARY KEY,user_id int NOT NULL REFERENCES users,
 login_at timestamptz NOT NULL DEFAULT now(),logout_at timestamptz,last_seen_at timestamptz NOT NULL DEFAULT now(),
 logout_reason text,legacy_attendance_id int UNIQUE REFERENCES attendance(id));
CREATE INDEX IF NOT EXISTS attendance_sessions_user_login_idx ON attendance_sessions(user_id,login_at DESC);
CREATE TABLE IF NOT EXISTS break_logs(id serial PRIMARY KEY,user_id int NOT NULL REFERENCES users,work_date date NOT NULL DEFAULT current_date,
 break_start timestamptz NOT NULL,break_end timestamptz,session_id int REFERENCES attendance_sessions(id));
CREATE INDEX IF NOT EXISTS break_logs_session_idx ON break_logs(session_id);
CREATE TABLE IF NOT EXISTS employee_shifts(id serial PRIMARY KEY,employee_id int NOT NULL REFERENCES users,
 starts_at timestamptz NOT NULL,ends_at timestamptz NOT NULL,assigned_by int NOT NULL REFERENCES users,
 created_at timestamptz NOT NULL DEFAULT now(),CHECK(ends_at>starts_at));
CREATE INDEX IF NOT EXISTS employee_shifts_starts_at_idx ON employee_shifts(starts_at);
CREATE TABLE IF NOT EXISTS admissions(id serial PRIMARY KEY,school_name text NOT NULL,student_name text NOT NULL,
 phone varchar(10) UNIQUE NOT NULL,city text NOT NULL,preferred_college text NOT NULL,
 stage text NOT NULL DEFAULT 'New' CHECK(stage IN('New','Contacted','Interested','Counseling','Application Started',
 'Documents Pending','Admitted/Enrolled','Not Proceeding')),
 assigned_college text NOT NULL DEFAULT '',college_fee numeric(12,2) NOT NULL DEFAULT 0 CHECK(college_fee>=0),
 fee_received numeric(12,2) NOT NULL DEFAULT 0 CHECK(fee_received>=0 AND fee_received<=college_fee),
 assigned_to int REFERENCES users,follow_up_date date,notes text NOT NULL DEFAULT '',
 created_at timestamptz NOT NULL DEFAULT now(),updated_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX IF NOT EXISTS admissions_assigned_stage_idx ON admissions(assigned_to,stage);
CREATE INDEX IF NOT EXISTS admissions_follow_up_idx ON admissions(follow_up_date);
