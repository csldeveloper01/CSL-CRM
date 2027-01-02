import os,csv,io,re,json,datetime as dt,uuid,secrets,hashlib,ssl,smtplib,logging,time
from pathlib import Path
from zipfile import BadZipFile
from typing import Literal,Optional
from decimal import Decimal,ROUND_HALF_UP
from email.message import EmailMessage
from urllib.parse import quote,urlparse
import jwt,bcrypt
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from openpyxl import Workbook
from fastapi import FastAPI,Depends,HTTPException,UploadFile,Header,File,Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse,FileResponse,StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel,Field
from sqlalchemy import create_engine,text
from sqlalchemy.exc import IntegrityError,DataError

database_url=os.environ["DATABASE_URL"].replace("postgresql://","postgresql+psycopg2://",1)
db=create_engine(database_url,connect_args={"options":"-c timezone=Asia/Kolkata"})
KEY=os.environ["SECRET_KEY"]
EVIDENCE_DIR=Path(os.environ.get("EVIDENCE_DIR","evidence"))
MAX_SCREENSHOT_SIZE=8*1024*1024
REFERRAL_BONUS_AMOUNT=Decimal("500.00")
SMTP_HOST=os.getenv("SMTP_HOST","smtp.gmail.com")
SMTP_PORT=int(os.getenv("SMTP_PORT","587"))
SMTP_USER=os.getenv("SMTP_USER","")
SMTP_PASSWORD=os.getenv("SMTP_PASSWORD","").replace(" ","").strip()
SMTP_FROM=os.getenv("SMTP_FROM","")
ADMIN_RESET_EMAIL=os.getenv("ADMIN_RESET_EMAIL","").strip().lower()
APP_BASE_URL=os.getenv("APP_BASE_URL","http://127.0.0.1:8000").rstrip("/")
logger=logging.getLogger(__name__)
app=FastAPI()
CORS_ORIGINS=[origin.strip().rstrip("/") for origin in os.getenv("CORS_ORIGINS","").split(",") if origin.strip()]
if CORS_ORIGINS:
    app.add_middleware(CORSMiddleware,allow_origins=CORS_ORIGINS,allow_methods=["*"],
                       allow_headers=["Authorization","Content-Type"])

def q(c,sql,**p):
    r=c.execute(text(sql),p)
    return [dict(x._mapping) for x in r] if r.returns_rows else []
def audit(c,u,action,old=None,new=None):
    q(c,"INSERT INTO audit_logs(user_id,action,old,new) VALUES(:u,:a,:o,:n)",u=u["id"],a=action,
      o=json.dumps(old,default=str),n=json.dumps(new,default=str))
def phone(s):
    if isinstance(s,float) and s.is_integer(): s=int(s)
    d=re.sub(r"\D","",str(s or ""))[-10:]
    if len(d)!=10: raise HTTPException(422,"Phone number needs 10 digits")
    return d

@app.exception_handler(IntegrityError)
@app.exception_handler(DataError)
def bad(req,e): return JSONResponse({"detail":"Duplicate or invalid value (phone, project or transaction reference)"},409)

@app.get("/api/health")
def health():
    return {"status":"ok"}

def run_legacy_database_setup():
    """Explicitly run the legacy schema updates and optional seed logic."""
    with db.begin() as c:
        q(c,"ALTER TABLE users ADD COLUMN IF NOT EXISTS email text")
        q(c,"ALTER TABLE users ADD COLUMN IF NOT EXISTS token_version int NOT NULL DEFAULT 0")
        q(c,"ALTER TABLE users ADD COLUMN IF NOT EXISTS approval_status text NOT NULL DEFAULT 'approved'")
        q(c,"ALTER TABLE users ADD COLUMN IF NOT EXISTS must_change_password bool NOT NULL DEFAULT false")
        q(c,"ALTER TABLE leads ADD COLUMN IF NOT EXISTS email text")
        q(c,"ALTER TABLE leads ADD COLUMN IF NOT EXISTS referred_by int REFERENCES users")
        q(c,"ALTER TABLE leads ADD COLUMN IF NOT EXISTS student_referrer_id int REFERENCES leads ON DELETE SET NULL")
        q(c,"ALTER TABLE users DROP CONSTRAINT IF EXISTS users_approval_status_check")
        q(c,"ALTER TABLE users ADD CONSTRAINT users_approval_status_check CHECK(approval_status IN('pending','approved','denied'))")
        q(c,"CREATE TABLE IF NOT EXISTS password_reset_tokens(token_hash text PRIMARY KEY,user_id int NOT NULL REFERENCES users,expires_at timestamptz NOT NULL,used_at timestamptz,created_at timestamptz NOT NULL DEFAULT now())")
        target_default=q(c,"SELECT pg_get_expr(d.adbin,d.adrelid) target_default FROM pg_attribute a JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum WHERE a.attrelid='users'::regclass AND a.attname='daily_target'")
        if target_default and target_default[0]["target_default"]=="50":
            q(c,"UPDATE users SET daily_target=100 WHERE role='employee' AND daily_target=50")
        q(c,"ALTER TABLE users ALTER COLUMN daily_target SET DEFAULT 100")
        q(c,"ALTER TABLE payments ADD COLUMN IF NOT EXISTS evidence_path text")
        q(c,"ALTER TABLE projects ADD COLUMN IF NOT EXISTS converted_by int REFERENCES users")
        q(c,"ALTER TABLE projects ADD COLUMN IF NOT EXISTS developer_id int REFERENCES users")
        q(c,"ALTER TABLE projects ADD COLUMN IF NOT EXISTS content_writer_id int REFERENCES users")
        q(c,"ALTER TABLE projects ADD COLUMN IF NOT EXISTS student_referral_bonus numeric(12,2) NOT NULL DEFAULT 0 CHECK(student_referral_bonus>=0 AND student_referral_bonus<=total)")
        q(c,"ALTER TABLE projects ADD COLUMN IF NOT EXISTS project_status text NOT NULL DEFAULT 'Converted' CHECK(project_status IN('Converted','Started','Content Writing','Development','Testing','Final Demonstration','Completed','On Hold'))")
        q(c,"ALTER TABLE projects ADD COLUMN IF NOT EXISTS github_url text")
        q(c,"UPDATE projects SET converted_by=submitted_by WHERE converted_by IS NULL")
        q(c,"""CREATE TABLE IF NOT EXISTS project_milestones(id serial PRIMARY KEY,project_id int NOT NULL REFERENCES projects ON DELETE CASCADE,
             ordinal int NOT NULL CHECK(ordinal BETWEEN 1 AND 4),name text NOT NULL,amount numeric(12,2) NOT NULL CHECK(amount>=0),
             status text NOT NULL DEFAULT 'Due' CHECK(status IN('Due','Submitted','Received')),UNIQUE(project_id,ordinal))""")
        q(c,"ALTER TABLE project_milestones DROP CONSTRAINT IF EXISTS project_milestones_status_check")
        q(c,"ALTER TABLE project_milestones ADD CONSTRAINT project_milestones_status_check CHECK(status IN('Due','Submitted','Received','Waived'))")
        q(c,"""CREATE TABLE IF NOT EXISTS referral_bonuses(
             id serial PRIMARY KEY,lead_id int NOT NULL UNIQUE REFERENCES leads ON DELETE CASCADE,
             project_id int NOT NULL UNIQUE REFERENCES projects ON DELETE CASCADE,
             employee_id int NOT NULL REFERENCES users,amount numeric(12,2) NOT NULL CHECK(amount>0),
             awarded_at timestamptz NOT NULL DEFAULT now())""")
        q(c,"CREATE INDEX IF NOT EXISTS referral_bonuses_employee_awarded_idx ON referral_bonuses(employee_id,awarded_at DESC)")
        q(c,"""CREATE TABLE IF NOT EXISTS student_referral_bonuses(
             id serial PRIMARY KEY,referred_lead_id int NOT NULL UNIQUE REFERENCES leads ON DELETE CASCADE,
             project_id int NOT NULL UNIQUE REFERENCES projects ON DELETE CASCADE,
             referrer_lead_id int NOT NULL REFERENCES leads ON DELETE CASCADE,
             amount numeric(12,2) NOT NULL CHECK(amount>0),awarded_at timestamptz NOT NULL DEFAULT now())""")
        q(c,"CREATE INDEX IF NOT EXISTS student_referral_bonuses_referrer_awarded_idx ON student_referral_bonuses(referrer_lead_id,awarded_at DESC)")
        q(c,"""INSERT INTO project_milestones(project_id,ordinal,name,amount)
             SELECT p.id,m.ordinal,m.name,
                    CASE WHEN m.ordinal=4 THEN p.total-round(p.total/4,2)*3 ELSE round(p.total/4,2) END
             FROM projects p CROSS JOIN (VALUES(1,'Advance'),(2,'Paperwork'),(3,'50% Code'),(4,'Final Demonstration')) AS m(ordinal,name)
             ON CONFLICT(project_id,ordinal) DO NOTHING""")
        q(c,"ALTER TABLE payments ADD COLUMN IF NOT EXISTS milestone_id int REFERENCES project_milestones")
        q(c,"CREATE UNIQUE INDEX IF NOT EXISTS payments_milestone_active_idx ON payments(milestone_id) WHERE milestone_id IS NOT NULL AND status IN('Pending','Verified')")
        q(c,"CREATE TABLE IF NOT EXISTS notifications(id serial PRIMARY KEY,recipient_id int NOT NULL REFERENCES users,project_id int REFERENCES projects ON DELETE CASCADE,message text NOT NULL,created_at timestamptz NOT NULL DEFAULT now(),read_at timestamptz)")
        q(c,"CREATE INDEX IF NOT EXISTS notifications_unread_idx ON notifications(recipient_id,created_at) WHERE read_at IS NULL")
        q(c,"CREATE TABLE IF NOT EXISTS attendance(id serial PRIMARY KEY,user_id int NOT NULL REFERENCES users,work_date date NOT NULL DEFAULT current_date,login_at timestamptz,logout_at timestamptz,UNIQUE(user_id,work_date))")
        q(c,"""CREATE TABLE IF NOT EXISTS attendance_sessions(
             id serial PRIMARY KEY,user_id int NOT NULL REFERENCES users,login_at timestamptz NOT NULL DEFAULT now(),
             logout_at timestamptz,last_seen_at timestamptz NOT NULL DEFAULT now(),logout_reason text,
             legacy_attendance_id int UNIQUE REFERENCES attendance(id))""")
        q(c,"CREATE INDEX IF NOT EXISTS attendance_sessions_user_login_idx ON attendance_sessions(user_id,login_at DESC)")
        q(c,"""INSERT INTO attendance_sessions(user_id,login_at,logout_at,last_seen_at,logout_reason,legacy_attendance_id)
             SELECT user_id,login_at,coalesce(logout_at,now()),coalesce(logout_at,now()),'Legacy record',id
             FROM attendance WHERE login_at IS NOT NULL
             ON CONFLICT(legacy_attendance_id) DO NOTHING""")
        q(c,"""CREATE TABLE IF NOT EXISTS break_logs(id serial PRIMARY KEY,user_id int NOT NULL REFERENCES users,
             work_date date NOT NULL DEFAULT current_date,break_start timestamptz NOT NULL,break_end timestamptz,
             session_id int REFERENCES attendance_sessions(id))""")
        q(c,"ALTER TABLE break_logs ADD COLUMN IF NOT EXISTS session_id int REFERENCES attendance_sessions(id)")
        q(c,"CREATE INDEX IF NOT EXISTS break_logs_session_idx ON break_logs(session_id)")
        q(c,"""UPDATE break_logs b SET session_id=s.id,break_end=coalesce(b.break_end,s.logout_at)
             FROM attendance_sessions s JOIN attendance a ON a.id=s.legacy_attendance_id
             WHERE b.session_id IS NULL AND b.user_id=s.user_id AND b.work_date=a.work_date""")
        q(c,"CREATE TABLE IF NOT EXISTS employee_shifts(id serial PRIMARY KEY,employee_id int NOT NULL REFERENCES users,starts_at timestamptz NOT NULL,ends_at timestamptz NOT NULL,assigned_by int NOT NULL REFERENCES users,created_at timestamptz NOT NULL DEFAULT now(),CHECK(ends_at>starts_at))")
        q(c,"CREATE INDEX IF NOT EXISTS employee_shifts_starts_at_idx ON employee_shifts(starts_at)")
        q(c,"""CREATE TABLE IF NOT EXISTS admissions(id serial PRIMARY KEY,school_name text NOT NULL,student_name text NOT NULL,
             phone varchar(10) UNIQUE NOT NULL,city text NOT NULL,preferred_college text NOT NULL,
             stage text NOT NULL DEFAULT 'New' CHECK(stage IN('New','Contacted','Interested','Counseling','Application Started',
             'Documents Pending','Admitted/Enrolled','Not Proceeding')),
             assigned_to int REFERENCES users,follow_up_date date,notes text NOT NULL DEFAULT '',
             created_at timestamptz NOT NULL DEFAULT now(),updated_at timestamptz NOT NULL DEFAULT now())""")
        q(c,"ALTER TABLE admissions ADD COLUMN IF NOT EXISTS assigned_college text NOT NULL DEFAULT ''")
        q(c,"ALTER TABLE admissions ADD COLUMN IF NOT EXISTS college_fee numeric(12,2) NOT NULL DEFAULT 0 CHECK(college_fee>=0)")
        q(c,"ALTER TABLE admissions ADD COLUMN IF NOT EXISTS fee_received numeric(12,2) NOT NULL DEFAULT 0 CHECK(fee_received>=0 AND fee_received<=college_fee)")
        q(c,"CREATE INDEX IF NOT EXISTS admissions_assigned_stage_idx ON admissions(assigned_to,stage)")
        q(c,"CREATE INDEX IF NOT EXISTS admissions_follow_up_idx ON admissions(follow_up_date)")
        EVIDENCE_DIR.mkdir(parents=True,exist_ok=True)
        if not q(c,"SELECT 1 FROM users LIMIT 1"):
            h=bcrypt.hashpw(os.environ["SEED_PASSWORD"].encode(),bcrypt.gensalt()).decode()
            for i,n in enumerate("Swetha Raagul Jayashree Priya Karthik Arun Divya Naveen".split()):
                q(c,"INSERT INTO users(name,username,password,role) VALUES(:n,:l,:h,:r)",n=n,l=n.lower(),h=h,r="management" if i<2 else "employee")
            if os.getenv("SEED_DEMO")=="1":
                for i in range(12):
                    q(c,"INSERT INTO leads(name,phone,college,department,source,assigned_to) VALUES(:n,:p,'DEMO College','CSE','DEMO',:a)",
                      n=f"DEMO Student {i+1}",p=f"00000000{i:02d}",a=3+i%6)
        if ADMIN_RESET_EMAIL:
            q(c,"UPDATE users SET email=:email WHERE role='management' AND active",email=ADMIN_RESET_EMAIL)

class Login(BaseModel): username:str; password:str
fails={}

class Signup(BaseModel):
    name:str=Field(min_length=2)
    username:str=Field(min_length=3)
    password:str=Field(min_length=8)

@app.post("/api/signup")
def signup(b:Signup):
    name=b.name.strip()
    username=b.username.strip().lower()
    if not name or not re.fullmatch(r"[a-z0-9_.-]+",username):
        raise HTTPException(422,"Name is required and username may contain letters, numbers, dots, underscores or hyphens")
    h=bcrypt.hashpw(b.password.encode(),bcrypt.gensalt()).decode()
    with db.begin() as c:
        q(c,"INSERT INTO users(name,username,password,role,approval_status) VALUES(:name,:username,:password,'employee','pending')",
          name=name,username=username,password=h)
    return {"ok":True,"message":"Account created. Please wait for management approval before signing in."}

@app.post("/api/login")
def login(b:Login):
    name=b.username.lower()
    n,since=fails.get(name,(0,dt.datetime.now()))
    if dt.datetime.now()-since>dt.timedelta(minutes=15): n,since=0,dt.datetime.now()
    if n>=5: raise HTTPException(429,"Too many attempts. Try again in 15 minutes")
    with db.begin() as c:
        r=q(c,"SELECT * FROM users WHERE username=:n",n=name)
        if not r or not bcrypt.checkpw(b.password.encode(),r[0]["password"].encode()):
            fails[name]=(n+1,since); raise HTTPException(401,"Wrong username or password")
        if not r[0]["active"]: raise HTTPException(401,"Account disabled")
        if r[0]["role"]=="employee" and r[0]["approval_status"]!="approved":
            if r[0]["approval_status"]=="denied":
                raise HTTPException(403,"Your account request was denied. Please contact management.")
            raise HTTPException(403,"Your account is waiting for management approval.")
        fails.pop(name,None)
        session=None
        if r[0]["role"]=="employee" and not r[0].get("must_change_password",False):
            session=q(c,"INSERT INTO attendance_sessions(user_id) VALUES(:id) RETURNING id",id=r[0]["id"])[0]
            audit(c,r[0],"attendance.login",new={"session_id":session["id"]})
        token=jwt.encode({"sub":str(r[0]["id"]),"ver":r[0]["token_version"],"exp":dt.datetime.now(dt.timezone.utc)+dt.timedelta(hours=10)},KEY,"HS256")
    return {"token":token,"name":r[0]["name"],"role":r[0]["role"],
            "designation":r[0].get("designation"),"daily_target":r[0].get("daily_target"),
            "attendance_session_id":session["id"] if session else None,
            "must_change_password":r[0].get("must_change_password",False)}

class ForgotPassword(BaseModel):
    username:str=Field(min_length=1,max_length=64)
    email:str=Field(min_length=3,max_length=254)

class ResetPassword(BaseModel):
    token:str=Field(min_length=32,max_length=256)
    password:str=Field(min_length=8,max_length=128)

reset_attempts={}

def send_password_reset_email(to_email,reset_url):
    message=EmailMessage()
    message["Subject"]="CSL CRM admin password reset"
    message["From"]=SMTP_FROM
    message["To"]=to_email
    message.set_content(f"Use this link to reset your CSL CRM password. It expires in 30 minutes and can only be used once:\n\n{reset_url}\n\nIf you did not request this, ignore this email.")
    with smtplib.SMTP(SMTP_HOST,SMTP_PORT,timeout=15) as server:
        server.ehlo()
        server.starttls(context=ssl.create_default_context())
        server.ehlo()
        server.login(SMTP_USER,SMTP_PASSWORD)
        server.send_message(message)

@app.post("/api/password/forgot")
def forgot_password(b:ForgotPassword):
    generic={"message":"If the details match an active management account, a reset link will be sent."}
    email=b.email.strip().lower()
    if not all((ADMIN_RESET_EMAIL,SMTP_HOST,SMTP_USER,SMTP_PASSWORD,SMTP_FROM)):
        raise HTTPException(503,"Password-reset email is not configured. Set the Gmail app password in the local .env file.")
    now=time.time()
    count,since=reset_attempts.get(email,(0,now))
    if now-since>900: count,since=0,now
    if count>=3:
        reset_attempts[email]=(count,since)
        return generic
    reset_attempts[email]=(count+1,since)
    with db.connect() as c:
        accounts=q(c,"SELECT id,email FROM users WHERE username=:username AND role='management' AND active AND lower(email)=:email",
                   username=b.username.strip().lower(),email=email)
    if not accounts:
        return generic
    token=secrets.token_urlsafe(32)
    token_hash=hashlib.sha256(token.encode()).hexdigest()
    with db.begin() as c:
        q(c,"UPDATE password_reset_tokens SET used_at=now() WHERE user_id=:i AND used_at IS NULL",i=accounts[0]["id"])
        q(c,"INSERT INTO password_reset_tokens(token_hash,user_id,expires_at) VALUES(:hash,:i,now()+interval '30 minutes')",
          hash=token_hash,i=accounts[0]["id"])
    reset_url=f"{APP_BASE_URL}/?reset_token={quote(token)}"
    try:
        send_password_reset_email(email,reset_url)
    except (smtplib.SMTPException,OSError):
        logger.exception("Could not send admin password reset email")
        with db.begin() as c:
            q(c,"UPDATE password_reset_tokens SET used_at=now() WHERE token_hash=:hash",hash=token_hash)
        raise HTTPException(503,"Could not send the reset email. Check the Gmail app password and SMTP settings.")
    return generic

@app.post("/api/password/reset")
def reset_password(b:ResetPassword):
    if len(b.password.encode())>72:
        raise HTTPException(422,"Password must be no more than 72 UTF-8 bytes")
    token_hash=hashlib.sha256(b.token.encode()).hexdigest()
    with db.begin() as c:
        record=q(c,"SELECT u.id,u.name,u.role FROM password_reset_tokens t JOIN users u ON u.id=t.user_id WHERE t.token_hash=:hash AND t.used_at IS NULL AND t.expires_at>now() AND u.role='management' AND u.active FOR UPDATE OF t",
                 hash=token_hash)
        if not record: raise HTTPException(400,"Reset link is invalid, expired, or already used")
        admin=record[0]
        encoded=bcrypt.hashpw(b.password.encode(),bcrypt.gensalt()).decode()
        q(c,"UPDATE users SET password=:password,token_version=token_version+1 WHERE id=:i",
          password=encoded,i=admin["id"])
        q(c,"UPDATE password_reset_tokens SET used_at=now() WHERE user_id=:i AND used_at IS NULL",i=admin["id"])
        audit(c,admin,"password.reset")
    return {"ok":True}

def authenticated_user(authorization:str=Header("")):
    try:
        claims=jwt.decode(authorization.removeprefix("Bearer "),KEY,["HS256"])
        uid=int(claims["sub"])
        token_version=int(claims.get("ver",0))
    except Exception: raise HTTPException(401,"Sign in again")
    with db.connect() as c:
        r=q(c,"""SELECT u.id,u.name,u.role,u.designation,u.daily_target,u.token_version,
                         COALESCE((to_jsonb(u)->>'must_change_password')::boolean,false) must_change_password
                  FROM users u WHERE u.id=:i AND u.active AND u.approval_status='approved'""",i=uid)
    if not r: raise HTTPException(401,"Account disabled or awaiting approval")
    if token_version!=r[0]["token_version"]: raise HTTPException(401,"Sign in again")
    return r[0]
def user(authorization:str=Header("")):
    u=authenticated_user(authorization)
    if u["must_change_password"]:
        raise HTTPException(403,"Change your temporary password before using the CRM")
    return u
def boss(u=Depends(user)):
    if u["role"]!="management": raise HTTPException(403,"Management only")
    return u

@app.get("/api/me")
def current_user(u=Depends(user)):
    return {"id":u["id"],"name":u["name"],"role":u["role"],
            "designation":u.get("designation"),"daily_target":u.get("daily_target"),
            "must_change_password":u["must_change_password"]}
def employee(u=Depends(user)):
    if u["role"]!="employee": raise HTTPException(403,"Employee account required")
    return u
def scope(u): return None if u["role"]=="management" else u["id"]
def own_lead(c,u,i):
    r=q(c,"SELECT * FROM leads WHERE id=:i AND (cast(:s as int) IS NULL OR assigned_to=:s)",i=i,s=scope(u))
    if not r: raise HTTPException(404,"Lead not found")
    return r[0]

class TemporaryPasswordChange(BaseModel):
    current_password:str=Field(min_length=1)
    new_password:str=Field(min_length=8,max_length=72)

@app.post("/api/password/change")
def change_temporary_password(b:TemporaryPasswordChange,u=Depends(authenticated_user)):
    if not u["must_change_password"]:
        raise HTTPException(409,"There is no temporary password to change")
    if len(b.new_password.encode())>72:
        raise HTTPException(422,"Password must be no more than 72 UTF-8 bytes")
    if b.current_password==b.new_password:
        raise HTTPException(422,"Choose a new password different from the temporary password")
    with db.begin() as c:
        account=q(c,"SELECT password,token_version FROM users WHERE id=:id AND active AND approval_status='approved' FOR UPDATE",id=u["id"])
        if not account:
            raise HTTPException(401,"Account disabled or awaiting approval")
        if not bcrypt.checkpw(b.current_password.encode(),account[0]["password"].encode()):
            raise HTTPException(400,"Temporary password is incorrect")
        password=bcrypt.hashpw(b.new_password.encode(),bcrypt.gensalt()).decode()
        updated=q(c,"""UPDATE users SET password=:password,must_change_password=false,
                        token_version=token_version+1 WHERE id=:id RETURNING token_version""",
                  password=password,id=u["id"])[0]
        audit(c,u,"user.temporary_password.change")
        token=jwt.encode({"sub":str(u["id"]),"ver":updated["token_version"],
                          "exp":dt.datetime.now(dt.timezone.utc)+dt.timedelta(hours=10)},KEY,"HS256")
    return {"token":token,"must_change_password":False}

class AttendanceSessionRequest(BaseModel):
    session_id:Optional[int]=None
    reason:Literal["Sign out","CRM closed"]="Sign out"

def require_active_attendance_session(c,u,session_id):
    session=q(c,"SELECT id FROM attendance_sessions WHERE id=:id AND user_id=:user AND logout_at IS NULL FOR UPDATE",
              id=session_id,user=u["id"])
    if not session: raise HTTPException(409,"Attendance session is closed. Refresh the CRM to start a new session.")
    q(c,"UPDATE attendance_sessions SET last_seen_at=now() WHERE id=:id",id=session_id)
    return session[0]

@app.post("/api/attendance/login")
def attendance_login(b:AttendanceSessionRequest,u=Depends(employee)):
    with db.begin() as c:
        if b.session_id is not None:
            previous=q(c,"SELECT id,logout_at,last_seen_at FROM attendance_sessions WHERE id=:id AND user_id=:user FOR UPDATE",
                       id=b.session_id,user=u["id"])
            if not previous: raise HTTPException(404,"Attendance session not found")
            row=previous[0]
            if row["logout_at"] is None and row["last_seen_at"]>=dt.datetime.now(dt.timezone.utc)-dt.timedelta(minutes=2):
                q(c,"UPDATE attendance_sessions SET last_seen_at=now() WHERE id=:id",id=row["id"])
                return {"session_id":row["id"]}
            if row["logout_at"] is None:
                q(c,"UPDATE attendance_sessions SET logout_at=last_seen_at,logout_reason='Connection lost (estimated)' WHERE id=:id",id=row["id"])
                q(c,"UPDATE break_logs SET break_end=coalesce(break_end,(SELECT logout_at FROM attendance_sessions WHERE id=:id)) WHERE session_id=:id AND break_end IS NULL",id=row["id"])
        session=q(c,"INSERT INTO attendance_sessions(user_id) VALUES(:id) RETURNING id",id=u["id"])[0]
        audit(c,u,"attendance.login",new={"session_id":session["id"]})
    return {"session_id":session["id"]}

@app.post("/api/attendance/heartbeat")
def attendance_heartbeat(b:AttendanceSessionRequest,u=Depends(employee)):
    if b.session_id is None: raise HTTPException(422,"Attendance session is required")
    with db.begin() as c:
        active=q(c,"UPDATE attendance_sessions SET last_seen_at=now() WHERE id=:id AND user_id=:user AND logout_at IS NULL RETURNING id",
                 id=b.session_id,user=u["id"])
        if not active: raise HTTPException(409,"Attendance session is closed. Refresh the CRM to start a new session.")
    return {"ok":True}

@app.post("/api/attendance/logout")
def attendance_logout(b:AttendanceSessionRequest,u=Depends(employee)):
    if b.session_id is None: raise HTTPException(422,"Attendance session is required")
    with db.begin() as c:
        session=q(c,"SELECT id,logout_at FROM attendance_sessions WHERE id=:id AND user_id=:user FOR UPDATE",
                  id=b.session_id,user=u["id"])
        if not session: raise HTTPException(404,"Attendance session not found")
        if session[0]["logout_at"] is None:
            ended=q(c,"""UPDATE attendance_sessions SET logout_at=now(),last_seen_at=now(),logout_reason=:reason
                        WHERE id=:id RETURNING logout_at""",id=b.session_id,reason=b.reason)[0]["logout_at"]
            q(c,"UPDATE break_logs SET break_end=coalesce(break_end,:ended) WHERE session_id=:id AND break_end IS NULL",
              id=b.session_id,ended=ended)
            audit(c,u,"attendance.logout",new={"session_id":b.session_id,"reason":b.reason})
    return {"ok":True}

@app.post("/api/attendance/break/start")
def break_start(b:AttendanceSessionRequest,u=Depends(employee)):
    if b.session_id is None: raise HTTPException(422,"Attendance session is required")
    with db.begin() as c:
        require_active_attendance_session(c,u,b.session_id)
        open_break=q(c,"SELECT id FROM break_logs WHERE session_id=:session AND break_end IS NULL LIMIT 1 FOR UPDATE",
                     session=b.session_id)
        if open_break: raise HTTPException(409,"A break is already in progress")
        q(c,"INSERT INTO break_logs(user_id,work_date,break_start,session_id) VALUES(:user,current_date,now(),:session)",
          user=u["id"],session=b.session_id)
        audit(c,u,"break.start",new={"session_id":b.session_id})
    return {"ok":True}

@app.post("/api/attendance/break/end")
def break_end(b:AttendanceSessionRequest,u=Depends(employee)):
    if b.session_id is None: raise HTTPException(422,"Attendance session is required")
    with db.begin() as c:
        require_active_attendance_session(c,u,b.session_id)
        open_break=q(c,"UPDATE break_logs SET break_end=now() WHERE session_id=:session AND break_end IS NULL RETURNING id",
                     session=b.session_id)
        if not open_break: raise HTTPException(409,"No active break")
        audit(c,u,"break.end",new={"session_id":b.session_id})
    return {"ok":True}

@app.get("/api/attendance/status")
def attendance_status(session_id:Optional[int]=None,u=Depends(employee)):
    with db.connect() as c:
        if session_id is None:
            sessions=q(c,"SELECT id FROM attendance_sessions WHERE user_id=:user ORDER BY login_at DESC,id DESC LIMIT 1",user=u["id"])
            if not sessions: return {"session_id":None,"login_at":None,"logout_at":None,"on_break":False,"break_seconds":0}
            session_id=sessions[0]["id"]
        attendance=q(c,"SELECT id,login_at,logout_at FROM attendance_sessions WHERE id=:id AND user_id=:user",
                     id=session_id,user=u["id"])
        if not attendance: raise HTTPException(404,"Attendance session not found")
        active=q(c,"SELECT break_start FROM break_logs WHERE session_id=:id AND break_end IS NULL LIMIT 1",id=session_id)
        breaks=q(c,"SELECT coalesce(sum(extract(epoch FROM (coalesce(break_end,now())-break_start))),0) seconds FROM break_logs WHERE session_id=:id",id=session_id)
        elapsed=q(c,"SELECT greatest(0,floor(extract(epoch FROM (coalesce(logout_at,now())-login_at)))::int) seconds FROM attendance_sessions WHERE id=:id",id=session_id)
    break_seconds=int(breaks[0]["seconds"] or 0)
    elapsed_seconds=int(elapsed[0]["seconds"] or 0)
    return {"session_id":attendance[0]["id"],"login_at":attendance[0]["login_at"],"logout_at":attendance[0]["logout_at"],
            "on_break":bool(active),"break_seconds":break_seconds,"elapsed_seconds":elapsed_seconds,
            "working_seconds":max(0,elapsed_seconds-break_seconds)}

def attendance_report_data(start,end):
    with db.connect() as c:
        staff=q(c,"SELECT id employee_id,name employee FROM users WHERE role='employee' AND active AND approval_status='approved' ORDER BY name")
        sessions=q(c,"""WITH selected AS (
                           SELECT s.id session_id,u.id employee_id,u.name employee,s.login_at,s.last_seen_at,
                                  CASE WHEN s.logout_at IS NOT NULL THEN s.logout_at
                                       WHEN s.last_seen_at<now()-interval '2 minutes' THEN s.last_seen_at END logout_at,
                                  CASE WHEN s.logout_at IS NOT NULL THEN coalesce(s.logout_reason,'Logged out')
                                       WHEN s.last_seen_at<now()-interval '2 minutes' THEN 'Connection lost (estimated)'
                                       ELSE 'Active' END status
                           FROM attendance_sessions s JOIN users u ON u.id=s.user_id
                           WHERE u.role='employee' AND s.login_at::date BETWEEN :start AND :end
                       ), durations AS (
                           SELECT s.session_id,s.employee_id,s.employee,s.login_at,s.logout_at,s.last_seen_at,s.status,
                                  greatest(0,floor(extract(epoch FROM (coalesce(s.logout_at,now())-s.login_at)))::int) elapsed_seconds,
                                  coalesce(sum(greatest(0,floor(extract(epoch FROM
                                      (coalesce(b.break_end,s.logout_at,now())-b.break_start)))::int)),0)::int break_seconds
                           FROM selected s LEFT JOIN break_logs b ON b.session_id=s.session_id
                           GROUP BY s.session_id,s.employee_id,s.employee,s.login_at,s.logout_at,s.last_seen_at,s.status
                       )
                       SELECT session_id,employee_id,employee,login_at,logout_at,last_seen_at,status,elapsed_seconds,
                              break_seconds,greatest(0,elapsed_seconds-break_seconds)::int working_seconds
                       FROM durations ORDER BY login_at DESC,session_id DESC""",start=start,end=end)
    employees={row["employee_id"]:{
        "employee_id":row["employee_id"],"employee":row["employee"],"sessions":0,"active_sessions":0,
        "first_login":None,"last_logout":None,"elapsed_seconds":0,"break_seconds":0,"working_seconds":0}
        for row in staff}
    for session in sessions:
        employee=employees.setdefault(session["employee_id"],{
            "employee_id":session["employee_id"],"employee":session["employee"],"sessions":0,"active_sessions":0,
            "first_login":None,"last_logout":None,"elapsed_seconds":0,"break_seconds":0,"working_seconds":0})
        employee["sessions"]+=1
        employee["active_sessions"]+=session["status"]=="Active"
        employee["first_login"]=min(employee["first_login"],session["login_at"]) if employee["first_login"] else session["login_at"]
        if session["logout_at"]:
            employee["last_logout"]=max(employee["last_logout"],session["logout_at"]) if employee["last_logout"] else session["logout_at"]
        for field in ("elapsed_seconds","break_seconds","working_seconds"):
            employee[field]+=session[field]
    return {"employees":sorted(employees.values(),key=lambda row:row["employee"].lower()),"sessions":sessions}

@app.get("/api/attendance/report")
def attendance_report(start:dt.date,end:dt.date,u=Depends(boss)):
    if end<start: raise HTTPException(422,"End date must be on or after start date")
    return attendance_report_data(start,end)

@app.get("/api/users")
def users(u=Depends(boss)):
    with db.connect() as c:
        return q(c,"""SELECT u.id,u.name,u.username,u.role,u.designation,u.daily_target,
                             COALESCE((to_jsonb(u)->>'must_change_password')::boolean,false) must_change_password
                      FROM users u WHERE u.active AND u.approval_status='approved' ORDER BY u.id""")

class EmployeeCreate(BaseModel):
    name:str=Field(min_length=2,max_length=120)
    username:str=Field(min_length=3,max_length=64)
    temporary_password:str=Field(min_length=8,max_length=72)
    designation:Optional[str]=Field(default=None,max_length=120)
    daily_target:int=Field(default=100,ge=1,le=1000)

@app.post("/api/users")
def create_employee(b:EmployeeCreate,u=Depends(boss)):
    name=b.name.strip()
    username=b.username.strip().lower()
    designation=b.designation.strip() or None if b.designation is not None else None
    if len(name)<2: raise HTTPException(422,"Name must contain at least 2 characters")
    if not re.fullmatch(r"[a-z0-9_.-]+",username):
        raise HTTPException(422,"Username may contain letters, numbers, dots, underscores or hyphens")
    if len(b.temporary_password.encode())>72:
        raise HTTPException(422,"Temporary password must be no more than 72 UTF-8 bytes")
    encoded=bcrypt.hashpw(b.temporary_password.encode(),bcrypt.gensalt()).decode()
    with db.begin() as c:
        if q(c,"SELECT id FROM users WHERE username=:username",username=username):
            raise HTTPException(409,"Username already exists")
        q(c,"ALTER TABLE users ADD COLUMN IF NOT EXISTS must_change_password bool NOT NULL DEFAULT false")
        created=q(c,"""INSERT INTO users(name,username,password,role,designation,daily_target,approval_status,must_change_password)
                        VALUES(:name,:username,:password,'employee',:designation,:daily_target,'approved',true)
                        RETURNING id,name,username,role,designation,daily_target,must_change_password""",
                  name=name,username=username,password=encoded,designation=designation,daily_target=b.daily_target)[0]
        audit(c,u,"user.create",new={k:created[k] for k in ("id","name","username","role","designation","daily_target")})
    return created

class UserUpdate(BaseModel):
    name:str=Field(min_length=1,max_length=120)
    role:Literal["management","employee"]
    designation:Optional[str]=Field(default=None,max_length=120)
    daily_target:Optional[int]=Field(default=None,ge=1,le=1000)

@app.patch("/api/users/{user_id}")
def update_user(user_id:int,b:UserUpdate,u=Depends(boss)):
    name=b.name.strip()
    if len(name)<2: raise HTTPException(422,"Name must contain at least 2 characters")
    with db.begin() as c:
        q(c,"SELECT pg_advisory_xact_lock(hashtext('csl_crm_user_account_update'))")
        current=q(c,"SELECT id,name,username,role,designation,daily_target FROM users WHERE id=:i AND active AND approval_status='approved' FOR UPDATE",i=user_id)
        if not current: raise HTTPException(404,"Active user not found")
        existing=current[0]
        if user_id==u["id"] and b.role!=existing["role"]:
            raise HTTPException(409,"You cannot change your own role")
        if existing["role"]=="management" and b.role=="employee":
            managers=q(c,"SELECT count(*)::int AS count FROM users WHERE role='management' AND active AND approval_status='approved' AND id<>:i",i=user_id)
            if managers[0]["count"]<1:
                raise HTTPException(409,"Cannot remove the last active Management account")
        designation=existing["designation"] if b.designation is None else b.designation.strip() or None
        daily_target=existing["daily_target"] if b.daily_target is None else b.daily_target
        if name==existing["name"] and b.role==existing["role"] and designation==existing["designation"] and daily_target==existing["daily_target"]:
            return existing
        updated=q(c,"""UPDATE users SET name=:name,role=:role,designation=:designation,daily_target=:daily_target,
                      token_version=token_version+CASE WHEN role<>:role THEN 1 ELSE 0 END
                      WHERE id=:i RETURNING id,name,username,role,designation,daily_target""",
                  name=name,role=b.role,designation=designation,daily_target=daily_target,i=user_id)
        audit(c,u,"user.update",old={k:existing[k] for k in ("id","name","username","role","designation","daily_target")},
              new={k:updated[0][k] for k in ("id","name","username","role","designation","daily_target")})
    return updated[0]

@app.get("/api/users/pending")
def pending_users(u=Depends(boss)):
    with db.connect() as c:
        return q(c,"SELECT id,name,username,designation,daily_target,approval_status,created_at FROM users WHERE role='employee' AND active AND approval_status='pending' ORDER BY created_at,id")

class EmployeeApproval(BaseModel):
    name:Optional[str]=Field(default=None,min_length=1,max_length=120)
    designation:Optional[str]=Field(default=None,max_length=120)
    daily_target:Optional[int]=Field(default=None,ge=1,le=1000)

@app.post("/api/users/{user_id}/approve")
def approve_user(user_id:int,b:EmployeeApproval,u=Depends(boss)):
    name=b.name.strip() if b.name is not None else None
    if name is not None and len(name)<2: raise HTTPException(422,"Name must contain at least 2 characters")
    designation=b.designation.strip() or None if b.designation is not None else None
    with db.begin() as c:
        approved=q(c,"""UPDATE users SET approval_status='approved',name=COALESCE(:name,name),
                        designation=COALESCE(:designation,designation),daily_target=COALESCE(:daily_target,daily_target)
                        WHERE id=:i AND role='employee' AND active AND approval_status='pending'
                        RETURNING id,name,username,designation,daily_target""",
                   name=name,designation=designation,daily_target=b.daily_target,i=user_id)
        if not approved: raise HTTPException(404,"Employee account request not found")
        audit(c,u,"user.approve",new=approved[0])
    return approved[0]

@app.post("/api/users/{user_id}/deny")
def deny_user(user_id:int,u=Depends(boss)):
    with db.begin() as c:
        denied=q(c,"UPDATE users SET approval_status='denied' WHERE id=:i AND role='employee' AND active AND approval_status='pending' RETURNING id,name,username,approval_status",
                 i=user_id)
        if not denied: raise HTTPException(404,"Pending employee account not found")
        audit(c,u,"user.deny",new=denied[0])
    return denied[0]

@app.patch("/api/users/{user_id}/deactivate")
def deactivate_user(user_id:int,u=Depends(boss)):
    if user_id==u["id"]:
        raise HTTPException(409,"You cannot deactivate your own account")
    with db.begin() as c:
        deactivated=q(c,"""UPDATE users
                        SET active=false,token_version=token_version+1
                        WHERE id=:i AND role='employee' AND active AND approval_status='approved'
                        RETURNING id,name,username,role,active""",
                       i=user_id)
        if not deactivated:
            raise HTTPException(404,"Active employee account not found")
        audit(c,u,"user.deactivate",new=deactivated[0])
    return deactivated[0]

@app.delete("/api/users/{user_id}")
def delete_user(user_id:int,u=Depends(boss)):
    if user_id==u["id"]:
        raise HTTPException(409,"You cannot delete your own account")
    evidence_paths=[]
    try:
        with db.begin() as c:
            q(c,"SELECT pg_advisory_xact_lock(hashtext('csl_crm_user_delete'))")
            target=q(c,"""SELECT id,name,username FROM users
                          WHERE id=:id AND role='employee' AND active AND approval_status='approved'
                          FOR UPDATE""",id=user_id)
            if not target:
                raise HTTPException(404,"Active employee account not found")
            lead_ids=[row["id"] for row in q(c,"SELECT id FROM leads WHERE assigned_to=:id OR referred_by=:id",id=user_id)]
            project_filter="""submitted_by=:id OR converted_by=:id OR developer_id=:id
                              OR content_writer_id=:id OR reviewed_by=:id"""
            project_params={"id":user_id}
            if lead_ids:
                project_filter+=" OR lead_id=ANY(:lead_ids)"
                project_params["lead_ids"]=lead_ids
            projects=q(c,f"SELECT id,lead_id FROM projects WHERE {project_filter} FOR UPDATE",**project_params)
            project_ids=[row["id"] for row in projects]
            lead_ids=sorted(set(lead_ids)|{row["lead_id"] for row in projects})

            q(c,"DELETE FROM password_reset_tokens WHERE user_id=:id",id=user_id)
            q(c,"DELETE FROM break_logs WHERE user_id=:id OR session_id IN (SELECT id FROM attendance_sessions WHERE user_id=:id)",id=user_id)
            q(c,"DELETE FROM attendance_sessions WHERE user_id=:id",id=user_id)
            q(c,"DELETE FROM attendance WHERE user_id=:id",id=user_id)
            q(c,"DELETE FROM employee_shifts WHERE employee_id=:id OR assigned_by=:id",id=user_id)
            q(c,"DELETE FROM employee_feedback WHERE employee_id=:id OR manager_id=:id",id=user_id)
            q(c,"DELETE FROM admissions WHERE assigned_to=:id",id=user_id)
            q(c,"""DELETE FROM audit_logs
                   WHERE user_id=:id OR (action LIKE 'user.%' AND
                       (old->>'id'=CAST(:id AS text) OR new->>'id'=CAST(:id AS text)))""",id=user_id)
            if project_ids:
                q(c,"DELETE FROM notifications WHERE recipient_id=:id OR project_id=ANY(:ids)",id=user_id,ids=project_ids)
                payment_filter="submitted_by=:id OR verified_by=:id OR project_id=ANY(:ids)"
                payment_params={"id":user_id,"ids":project_ids}
            else:
                q(c,"DELETE FROM notifications WHERE recipient_id=:id",id=user_id)
                payment_filter="submitted_by=:id OR verified_by=:id"
                payment_params={"id":user_id}
            evidence_paths=[row["evidence_path"] for row in q(c,f"SELECT evidence_path FROM payments WHERE {payment_filter}",**payment_params) if row["evidence_path"]]
            q(c,f"DELETE FROM payments WHERE {payment_filter}",**payment_params)
            if lead_ids or project_ids:
                conditions=["employee_id=:id"]
                params={"id":user_id}
                if lead_ids:
                    conditions.append("lead_id=ANY(:lead_ids)")
                    params["lead_ids"]=lead_ids
                if project_ids:
                    conditions.append("project_id=ANY(:project_ids)")
                    params["project_ids"]=project_ids
                q(c,"DELETE FROM referral_bonuses WHERE "+" OR ".join(conditions),**params)
            else:
                q(c,"DELETE FROM referral_bonuses WHERE employee_id=:id",id=user_id)
            if lead_ids:
                q(c,"DELETE FROM calls WHERE user_id=:id OR lead_id=ANY(:lead_ids)",id=user_id,lead_ids=lead_ids)
            else:
                q(c,"DELETE FROM calls WHERE user_id=:id",id=user_id)
            if project_ids:
                q(c,"DELETE FROM projects WHERE id=ANY(:ids)",ids=project_ids)
            if lead_ids:
                q(c,"DELETE FROM leads WHERE id=ANY(:ids)",ids=lead_ids)
            q(c,"DELETE FROM users WHERE id=:id",id=user_id)
    except IntegrityError as error:
        logger.exception("Could not permanently delete employee %s because linked data remains",user_id)
        raise HTTPException(409,"Employee could not be deleted because linked CRM records remain") from error
    failed_evidence_cleanup=False
    for filename in set(evidence_paths):
        if not re.fullmatch(r"[0-9a-f]{32}\.(?:jpe?g|png|webp)",filename):
            logger.error("Skipping unsafe payment evidence filename during employee deletion")
            failed_evidence_cleanup=True
            continue
        try:
            (EVIDENCE_DIR/filename).unlink(missing_ok=True)
        except OSError:
            logger.exception("Could not remove payment evidence during employee deletion")
            failed_evidence_cleanup=True
    if failed_evidence_cleanup:
        raise HTTPException(500,"Employee and CRM records were deleted, but some payment evidence files could not be removed")
    return {"deleted":True,"id":target[0]["id"],"username":target[0]["username"]}

class EmployeeFeedbackCreate(BaseModel):
    message:str=Field(min_length=1,max_length=2000)

@app.get("/api/users/{user_id}/feedback")
def list_employee_feedback(user_id:int,u=Depends(boss)):
    with db.connect() as c:
        if not q(c,"SELECT id FROM users WHERE id=:i AND role='employee' AND active AND approval_status='approved'",i=user_id):
            raise HTTPException(404,"Active employee not found")
        return q(c,"""SELECT f.id,f.employee_id,f.message,f.created_at,m.name manager_name
                       FROM employee_feedback f JOIN users m ON m.id=f.manager_id
                       WHERE f.employee_id=:i ORDER BY f.created_at DESC,f.id DESC""",i=user_id)

@app.post("/api/users/{user_id}/feedback")
def add_employee_feedback(user_id:int,b:EmployeeFeedbackCreate,u=Depends(boss)):
    message=b.message.strip()
    if not message: raise HTTPException(422,"Feedback cannot be blank")
    with db.begin() as c:
        if not q(c,"SELECT id FROM users WHERE id=:i AND role='employee' AND active AND approval_status='approved' FOR UPDATE",i=user_id):
            raise HTTPException(404,"Active employee not found")
        feedback=q(c,"""INSERT INTO employee_feedback(employee_id,manager_id,message)
                        VALUES(:employee,:manager,:message)
                        RETURNING id,employee_id,message,created_at""",
                   employee=user_id,manager=u["id"],message=message)[0]
        audit(c,u,"employee.feedback",new=feedback)
    return {**feedback,"manager_name":u["name"]}

@app.get("/api/employee/feedback")
def own_employee_feedback(u=Depends(employee)):
    with db.connect() as c:
        return q(c,"""SELECT f.id,f.message,f.created_at,m.name manager_name
                       FROM employee_feedback f JOIN users m ON m.id=f.manager_id
                       WHERE f.employee_id=:i ORDER BY f.created_at DESC,f.id DESC""",i=u["id"])

class ShiftAssignment(BaseModel):
    employee_ids:list[int]=Field(min_length=1)
    starts_at:dt.datetime
    ends_at:dt.datetime

def kolkata_time(value):
    zone=dt.timezone(dt.timedelta(hours=5,minutes=30))
    return value.replace(tzinfo=zone) if value.tzinfo is None else value.astimezone(zone)

@app.get("/api/shifts")
def shifts(start:dt.date,end:dt.date,u=Depends(user)):
    if end<start: raise HTTPException(422,"End date must be on or after start date")
    with db.connect() as c:
        return q(c,"""SELECT s.id,s.employee_id,u.name employee,s.starts_at,s.ends_at
                       FROM employee_shifts s JOIN users u ON u.id=s.employee_id
                       WHERE s.starts_at::date BETWEEN :a AND :b
                       AND (cast(:scope as int) IS NULL OR s.employee_id=:scope)
                       ORDER BY s.starts_at,u.name""",a=start,b=end,scope=scope(u))

@app.post("/api/shifts")
def assign_shifts(b:ShiftAssignment,u=Depends(boss)):
    starts_at,ends_at=kolkata_time(b.starts_at),kolkata_time(b.ends_at)
    if ends_at<=starts_at: raise HTTPException(422,"Shift end must be after its start")
    employee_ids=sorted(set(b.employee_ids))
    with db.begin() as c:
        valid=q(c,"SELECT id FROM users WHERE id=ANY(:ids) AND role='employee' AND active AND approval_status='approved'",ids=employee_ids)
        if len(valid)!=len(employee_ids): raise HTTPException(422,"Select active, approved employees only")
        conflicts=q(c,"""SELECT u.name FROM employee_shifts s JOIN users u ON u.id=s.employee_id
                         WHERE s.employee_id=ANY(:ids) AND s.starts_at<:end AND s.ends_at>:start LIMIT 1""",
                    ids=employee_ids,start=starts_at,end=ends_at)
        if conflicts: raise HTTPException(409,f"{conflicts[0]['name']} already has an overlapping shift")
        added=[]
        for employee_id in employee_ids:
            row=q(c,"""INSERT INTO employee_shifts(employee_id,starts_at,ends_at,assigned_by)
                        VALUES(:employee,:start,:end,:manager)
                        RETURNING id,employee_id,starts_at,ends_at""",
                  employee=employee_id,start=starts_at,end=ends_at,manager=u["id"])[0]
            added.append(row)
        audit(c,u,"shift.assign",new=added)
    return added

@app.delete("/api/shifts/{shift_id}")
def delete_shift(shift_id:int,u=Depends(boss)):
    with db.begin() as c:
        removed=q(c,"DELETE FROM employee_shifts WHERE id=:id RETURNING id,employee_id,starts_at,ends_at",id=shift_id)
        if not removed: raise HTTPException(404,"Shift not found")
        audit(c,u,"shift.cancel",old=removed[0])
    return {"ok":True}

class DailyTarget(BaseModel):
    daily_target:int=Field(ge=1,le=1000)

@app.patch("/api/users/{user_id}/target")
def update_daily_target(user_id:int,b:DailyTarget,u=Depends(boss)):
    with db.begin() as c:
        updated=q(c,"UPDATE users SET daily_target=:target WHERE id=:i AND role='employee' AND active AND approval_status='approved' RETURNING id,name,daily_target",
                  target=b.daily_target,i=user_id)
        if not updated: raise HTTPException(404,"Active employee not found")
        audit(c,u,"user.daily_target",old={"id":user_id},new=updated[0])
    return updated[0]

LISTS={
 "leads":("""SELECT l.id,l.name,l.phone,l.email,l.college,l.department,l.academic_year,l.interest,l.source,
             l.assigned_to,l.notes,l.last_contacted,l.next_followup,l.created_at,l.status,
             employee.name employee,referrer.name referral_by,student_referrer.name student_referral_by
             FROM leads l LEFT JOIN users employee ON employee.id=l.assigned_to
             LEFT JOIN users referrer ON referrer.id=l.referred_by
             LEFT JOIN leads student_referrer ON student_referrer.id=l.student_referrer_id""","l.assigned_to=:s","l.id"),
 "calls":("SELECT c.id,l.name student,l.phone,u.name employee,c.called_at,c.source,c.outcome,c.duration_sec,c.followup_date,c.verification,c.notes FROM calls c JOIN leads l ON l.id=c.lead_id JOIN users u ON u.id=c.user_id","c.user_id=:s","c.id"),
 "projects":("""SELECT p.id,l.name student,l.college,p.title,p.category,p.team_size,p.team_members,p.total,
                 p.student_referral_bonus referral_bonus,p.total-p.student_referral_bonus net_total,p.advance,
                 coalesce((SELECT sum(y.amount) FROM payments y WHERE y.project_id=p.id AND y.status='Verified'),0) paid_total,
                 greatest(p.total-p.student_referral_bonus-coalesce(
                   (SELECT sum(y.amount) FROM payments y WHERE y.project_id=p.id AND y.status='Verified'),0),0) balance,
                 p.approval,p.project_status,p.github_url,p.converted_by converted_by_id,cv.name converted_by,
                 p.developer_id,dv.name developer,p.content_writer_id,wv.name content_writer,u.name employee
                 FROM projects p JOIN leads l ON l.id=p.lead_id JOIN users u ON u.id=p.submitted_by
                 LEFT JOIN users cv ON cv.id=p.converted_by LEFT JOIN users dv ON dv.id=p.developer_id
                 LEFT JOIN users wv ON wv.id=p.content_writer_id""",
                "(p.submitted_by=:s OR p.converted_by=:s OR p.developer_id=:s OR p.content_writer_id=:s)","p.id"),
 "payments":("SELECT y.id,y.project_id,l.name student,pm.name milestone,y.paid_on,y.amount,y.mode,y.reference,u.name submitted_by,y.status,y.remarks,(y.evidence_path IS NOT NULL) has_screenshot FROM payments y JOIN projects p ON p.id=y.project_id LEFT JOIN project_milestones pm ON pm.id=y.milestone_id JOIN leads l ON l.id=p.lead_id JOIN users u ON u.id=y.submitted_by","p.submitted_by=:s","y.id"),
}
@app.get("/api/list/{kind}")
def listing(kind:str,page:int=0,search:str="",assigned_to:Optional[int]=None,u=Depends(user)):
    if kind not in LISTS: raise HTTPException(404)
    if assigned_to is not None and (kind!="leads" or u["role"]!="management"):
        raise HTTPException(403,"Management lead filters only")
    sql,owner,key=LISTS[kind]
    where=f"(cast(:s as int) IS NULL OR {owner})"
    if assigned_to is not None:
        where+=" AND l.assigned_to=:assigned_to"
    params={"s":scope(u),"f":f"%{search}%","o":max(page,0)*50}
    if assigned_to is not None:
        params["assigned_to"]=assigned_to
    with db.connect() as c:
        return q(c,f"SELECT * FROM ({sql} WHERE {where} ORDER BY {key} DESC) t WHERE t::text ILIKE :f LIMIT 50 OFFSET :o",
                 **params)

@app.get("/api/leads/assignment-summary")
def lead_assignment_summary(u=Depends(boss)):
    with db.connect() as c:
        employees=q(c,"""SELECT u.id,u.name,u.active,u.approval_status,count(l.id)::int assigned_count
                         FROM users u LEFT JOIN leads l ON l.assigned_to=u.id
                         WHERE u.role='employee' AND u.active AND u.approval_status='approved'
                         GROUP BY u.id,u.name,u.active,u.approval_status
                         ORDER BY u.name""")
        totals=q(c,"""SELECT count(*)::int total_count,
                       count(*) FILTER(WHERE l.assigned_to IS NULL)::int unassigned_count,
                       count(*) FILTER(WHERE l.assigned_to IS NOT NULL AND NOT EXISTS(
                           SELECT 1 FROM users employee
                           WHERE employee.id=l.assigned_to AND employee.role='employee'
                             AND employee.active AND employee.approval_status='approved'
                       ))::int inactive_assigned_count
                       FROM leads l""")[0]
    return {"employees":employees,**totals}

@app.post("/api/leads/distribute-unassigned")
def distribute_unassigned_leads(u=Depends(boss)):
    with db.begin() as c:
        q(c,"SELECT pg_advisory_xact_lock(hashtext('csl_crm_unassigned_lead_distribution'))")
        unassigned=q(c,"SELECT id FROM leads WHERE assigned_to IS NULL ORDER BY id FOR UPDATE")
        if not unassigned:
            return {"assigned":0,"distribution":{}}
        employees=q(c,"SELECT id,name FROM users WHERE role='employee' AND active AND approval_status='approved' ORDER BY id FOR UPDATE")
        if not employees:
            raise HTTPException(409,"Create or activate an employee account before distributing leads")
        ids=[employee["id"] for employee in employees]
        counts=q(c,"SELECT assigned_to,count(*)::int assigned FROM leads WHERE assigned_to=ANY(:ids) GROUP BY assigned_to",ids=ids)
        assigned={row["assigned_to"]:row["assigned"] for row in counts}
        distribution={}
        for lead in unassigned:
            employee=min(employees,key=lambda item:(assigned.get(item["id"],0),item["id"]))
            q(c,"UPDATE leads SET assigned_to=:employee WHERE id=:lead AND assigned_to IS NULL",
              employee=employee["id"],lead=lead["id"])
            assigned[employee["id"]]=assigned.get(employee["id"],0)+1
            distribution[employee["name"]]=distribution.get(employee["name"],0)+1
        audit(c,u,"lead.distribute_unassigned",new={"assigned":len(unassigned),"distribution":distribution})
    return {"assigned":len(unassigned),"distribution":distribution}

@app.post("/api/leads/rebalance")
def rebalance_leads(u=Depends(boss)):
    with db.begin() as c:
        q(c,"SELECT pg_advisory_xact_lock(hashtext('csl_crm_unassigned_lead_distribution'))")
        q(c,"LOCK TABLE leads IN SHARE ROW EXCLUSIVE MODE")
        leads=q(c,"SELECT id FROM leads ORDER BY id FOR UPDATE")
        employees=q(c,"SELECT id,name FROM users WHERE role='employee' AND active AND approval_status='approved' ORDER BY id FOR UPDATE")
        if not leads:
            return {"total":0,"changed":0,"distribution":{}}
        if not employees:
            raise HTTPException(409,"Create or activate an employee account before rebalancing leads")
        lead_ids=[lead["id"] for lead in leads]
        employee_ids=[employees[index%len(employees)]["id"] for index in range(len(leads))]
        changed=q(c,"""UPDATE leads AS l SET assigned_to=allocation.employee_id
                       FROM unnest(CAST(:lead_ids AS integer[]),CAST(:employee_ids AS integer[]))
                            AS allocation(lead_id,employee_id)
                       WHERE l.id=allocation.lead_id
                         AND l.assigned_to IS DISTINCT FROM allocation.employee_id
                       RETURNING l.id""",lead_ids=lead_ids,employee_ids=employee_ids)
        distribution={}
        employee_names={employee["id"]:employee["name"] for employee in employees}
        for employee_id in employee_ids:
            employee_name=employee_names[employee_id]
            distribution[employee_name]=distribution.get(employee_name,0)+1
        audit(c,u,"lead.rebalance",new={"total":len(leads),"changed":len(changed),"distribution":distribution})
    return {"total":len(leads),"changed":len(changed),"distribution":distribution}

@app.get("/api/management/project-payments")
def project_payment_ledger(page:int=0,search:str="",u=Depends(boss)):
    with db.connect() as c:
        return q(c,"""SELECT p.id project_id,p.title project_title,l.name student,l.college,
                       p.approval project_approval,p.project_status,converter.name converted_by,
                       developer.name developer,writer.name content_writer,
                       p.total gross_total,p.student_referral_bonus referral_bonus,
                       p.total-p.student_referral_bonus net_total,
                       coalesce((SELECT sum(verified.amount) FROM payments verified
                                 WHERE verified.project_id=p.id AND verified.status='Verified'),0) paid_total,
                       greatest(p.total-p.student_referral_bonus-coalesce(
                         (SELECT sum(verified.amount) FROM payments verified
                          WHERE verified.project_id=p.id AND verified.status='Verified'),0),0) balance,
                       m.id milestone_id,m.ordinal,m.name milestone,m.amount milestone_amount,m.status milestone_status,
                       payment.id payment_id,payment.paid_on,payment.amount paid_amount,payment.mode,payment.reference,
                       coalesce(payment.status,'Not submitted') payment_status,submitter.name submitted_by,
                       (payment.evidence_path IS NOT NULL) has_screenshot
                       FROM project_milestones m
                       JOIN projects p ON p.id=m.project_id
                       JOIN leads l ON l.id=p.lead_id
                       LEFT JOIN users converter ON converter.id=p.converted_by
                       LEFT JOIN users developer ON developer.id=p.developer_id
                       LEFT JOIN users writer ON writer.id=p.content_writer_id
                       LEFT JOIN LATERAL (
                           SELECT id,paid_on,amount,mode,reference,status,submitted_by,evidence_path
                           FROM payments WHERE milestone_id=m.id ORDER BY id DESC LIMIT 1
                       ) payment ON true
                       LEFT JOIN users submitter ON submitter.id=payment.submitted_by
                       WHERE (:search='' OR concat_ws(' ',p.title,l.name,l.college,converter.name,
                             developer.name,writer.name,m.name,m.status,payment.status,submitter.name) ILIKE :pattern)
                       ORDER BY p.created_at DESC,p.id DESC,m.ordinal
                       LIMIT 50 OFFSET :offset""",
                 search=search,pattern=f"%{search}%",offset=max(page,0)*50)

class Lead(BaseModel):
    name:str=Field(min_length=1); phone:str; email:str=""; college:str=""; department:str=""; academic_year:str=""; interest:str=""; source:str=""; notes:str=""; assigned_to:Optional[int]=None
INS="INSERT INTO leads(name,phone,email,college,department,academic_year,interest,source,notes,assigned_to) VALUES(:name,:phone,:email,:college,:department,:academic_year,:interest,:source,:notes,:assigned_to)"
@app.post("/api/leads")
def add_lead(b:Lead,u=Depends(boss)):
    d=b.model_dump(); d["phone"]=phone(b.phone)
    with db.begin() as c: q(c,INS,**d); audit(c,u,"lead.create",new=d)
    return {"ok":True}
@app.post("/api/leads/import")
def import_leads(file:UploadFile,u=Depends(boss)):
    rows=list(csv.DictReader(io.StringIO(file.file.read().decode("utf-8-sig",errors="replace"))))
    added=skipped=0
    with db.begin() as c:
        emps=[x["id"] for x in q(c,"SELECT id FROM users WHERE role='employee' AND active AND approval_status='approved' ORDER BY id")]
        for r in rows:
            d={k:(r.get(k) or "").strip() for k in Lead.model_fields if k!="assigned_to"}
            try: d["phone"]=phone(d["phone"])
            except HTTPException: skipped+=1; continue
            d["assigned_to"]=emps[added%len(emps)] if emps else None
            if d["name"] and q(c,INS+" ON CONFLICT(phone) DO NOTHING RETURNING id",**d): added+=1
            else: skipped+=1
        audit(c,u,"lead.import",new={"added":added,"skipped":skipped})
    return {"added":added,"skipped":skipped}

@app.post("/api/leads/import-xlsx")
def import_employee_leads(file:UploadFile,u=Depends(boss)):
    if not file.filename or Path(file.filename).suffix.lower()!=".xlsx":
        raise HTTPException(422,"Upload an Excel .xlsx workbook")
    contents=file.file.read(10*1024*1024+1)
    if len(contents)>10*1024*1024:
        raise HTTPException(413,"Excel workbook must be smaller than 10 MB")
    try:
        workbook=load_workbook(io.BytesIO(contents),read_only=True,data_only=True)
    except (BadZipFile,InvalidFileException,KeyError,OSError):
        raise HTTPException(422,"Could not read this .xlsx workbook")
    sheet=workbook.active
    header=next(sheet.iter_rows(min_row=1,max_row=1,values_only=True),None)
    if not header:
        workbook.close()
        raise HTTPException(422,"Workbook must have a header row for name and phone/number")
    aliases={
        "name":{"name","studentname","studentsname","studentfullname","fullname","leadname"},
        "phone":{"phone","number","phonenumber","mobilenumber","mobile","contact","contactnumber"},
        "email":{"email","emailid","mail","mailid","emailaddress"},
        "college":{"college","collegename"},
        "department":{"department","dept","dep"},
    }
    columns={}
    for index,value in enumerate(header):
        normalized=re.sub(r"[^a-z0-9]","",str(value or "").lower())
        for field,names in aliases.items():
            if normalized in names and field not in columns:
                columns[field]=index
    missing=[field for field in ("name","phone") if field not in columns]
    if missing:
        workbook.close()
        raise HTTPException(422,"Workbook needs columns for name and phone/number")
    added=skipped=processed=0
    distribution={}
    issues=[]
    with db.begin() as c:
        employees=q(c,"SELECT u.id,u.name,count(l.id)::int assigned FROM users u LEFT JOIN leads l ON l.assigned_to=u.id WHERE u.role='employee' AND u.active AND u.approval_status='approved' GROUP BY u.id,u.name ORDER BY u.id")
        if not employees:
            workbook.close()
            raise HTTPException(409,"Create or activate an employee account before importing leads")
        start=min(range(len(employees)),key=lambda i:(employees[i]["assigned"],employees[i]["id"]))
        for row_number,row in enumerate(sheet.iter_rows(min_row=2,values_only=True),start=2):
            values={field:(row[index] if index<len(row) else None) for field,index in columns.items()}
            if not any(value is not None and str(value).strip() for value in values.values()):
                continue
            processed+=1
            if processed>20000:
                workbook.close()
                raise HTTPException(413,"Excel workbook can contain at most 20,000 non-empty data rows")
            name,raw_phone,college=(values.get(field) for field in ("name","phone","college"))
            normalized_name=str(name or "").strip()
            try:
                normalized_phone=phone(raw_phone)
            except HTTPException:
                skipped+=1
                issues.append({
                    "row":row_number,
                    "name":normalized_name or "NIL",
                    "phone":"NIL",
                    "source_phone":str(raw_phone or "").strip(),
                    "issue":"Missing phone number" if raw_phone is None or not str(raw_phone).strip() else "Invalid phone number",
                })
                continue
            if not normalized_name:
                skipped+=1
                issues.append({"row":row_number,"name":"NIL","phone":normalized_phone,"source_phone":"","issue":"Missing name"})
                continue
            details={
                "name":normalized_name,
                "phone":normalized_phone,
                "email":str(values.get("email") or "").strip(),
                "college":str(college or "").strip(),
                "department":str(values.get("department") or "").strip(),
                "academic_year":"",
                "interest":"",
                "source":"Admin Excel Import",
                "notes":"",
                "assigned_to":employees[(start+added)%len(employees)]["id"],
            }
            inserted=q(c,INS+" ON CONFLICT(phone) DO NOTHING RETURNING id",**details)
            if inserted:
                employee=employees[(start+added)%len(employees)]
                distribution[employee["name"]]=distribution.get(employee["name"],0)+1
                added+=1
            else:
                skipped+=1
                issues.append({
                    "row":row_number,
                    "name":normalized_name,
                    "phone":normalized_phone,
                    "source_phone":str(raw_phone or "").strip(),
                    "issue":"Duplicate phone number",
                })
        audit(c,u,"lead.import.xlsx",new={"added":added,"skipped":skipped,"distribution":distribution})
    workbook.close()
    return {"added":added,"skipped":skipped,"distribution":distribution,"issues":issues}
class Assign(BaseModel): assigned_to:int
@app.patch("/api/leads/{i}")
def assign(i:int,b:Assign,u=Depends(boss)):
    with db.begin() as c:
        old=own_lead(c,u,i)
        if not q(c,"SELECT id FROM users WHERE id=:id AND role='employee' AND active AND approval_status='approved'",id=b.assigned_to):
            raise HTTPException(422,"Select an active, approved employee")
        q(c,"UPDATE leads SET assigned_to=:a WHERE id=:i",a=b.assigned_to,i=i)
        audit(c,u,"lead.reassign",{"id":i,"to":old["assigned_to"]},{"id":i,"to":b.assigned_to})
    return {"ok":True}

class LeadStatusUpdate(BaseModel):
    status:Literal["New","Not Contacted","Contacted","Interested","Follow-up Required","Not Interested"]
    next_followup:Optional[dt.date]=None

@app.patch("/api/leads/{i}/status")
def update_lead_status(i:int,b:LeadStatusUpdate,u=Depends(employee)):
    if b.status=="Follow-up Required" and b.next_followup is None:
        raise HTTPException(422,"Choose a follow-up date")
    with db.begin() as c:
        old=own_lead(c,u,i)
        if old["status"]=="Converted":
            raise HTTPException(409,"This lead is already converted through an approved project")
        followup=b.next_followup if b.status=="Follow-up Required" else None
        updated=q(c,"""UPDATE leads SET status=:status,next_followup=:followup
                       WHERE id=:id AND assigned_to=:employee
                       RETURNING id,name,status,next_followup""",
                  id=i,employee=u["id"],status=b.status,followup=followup)[0]
        audit(c,u,"lead.status",{"id":i,"status":old["status"],"next_followup":old["next_followup"]},updated)
    return updated

class ReferralLead(BaseModel):
    name:str=Field(min_length=1,max_length=200)
    phone:str
    email:str=""
    college:str=""
    department:str=""
    student_referrer_phone:str=""

@app.post("/api/leads/referrals")
def add_referral_lead(b:ReferralLead,u=Depends(employee)):
    details=b.model_dump()
    details["name"]=details["name"].strip()
    if not details["name"]:
        raise HTTPException(422,"Name is required")
    details["phone"]=phone(details["phone"])
    details["email"]=details["email"].strip()
    details["college"]=details["college"].strip()
    details["department"]=details["department"].strip()
    student_referrer_phone=details.pop("student_referrer_phone").strip()
    referrer_phone=phone(student_referrer_phone) if student_referrer_phone else None
    if referrer_phone==details["phone"]:
        raise HTTPException(422,"A student cannot refer themselves")
    with db.begin() as c:
        student_referrer=None
        if referrer_phone:
            referrers=q(c,"""SELECT l.id,l.name FROM leads l
                             WHERE l.phone=:phone AND l.status='Converted'
                               AND EXISTS(SELECT 1 FROM projects p WHERE p.lead_id=l.id AND p.approval='Approved')
                             FOR SHARE""",phone=referrer_phone)
            if not referrers:
                raise HTTPException(422,"Student referrers must already have an approved project")
            student_referrer=referrers[0]
        lead=q(c,"""INSERT INTO leads(name,phone,email,college,department,source,assigned_to,referred_by,student_referrer_id)
                     VALUES(:name,:phone,:email,:college,:department,:source,:employee,:referred_by,:student_referrer_id)
                     RETURNING id,name,phone""",
               **details,employee=u["id"],
               source="Student referral" if student_referrer else "Employee referral",
               referred_by=None if student_referrer else u["id"],
               student_referrer_id=student_referrer["id"] if student_referrer else None)[0]
        audit(c,u,"lead.referral",new={"lead_id":lead["id"],"phone":lead["phone"],
                                      "student_referrer_id":student_referrer["id"] if student_referrer else None})
    message=("Referral added. The ₹500 student bonus will reduce the project's final milestone first and is awarded "
             "after management approves the project." if student_referrer else
             "Referral added. The ₹500 employee bonus is awarded after management approves their project.")
    return {"ok":True,"lead":lead,"message":message}

@app.get("/api/management/referral-bonuses")
def management_referral_bonuses(u=Depends(boss)):
    with db.connect() as c:
        return q(c,"""SELECT b.id,'Employee' referrer_type,employee.name referrer,lead.name referred_student,
                       lead.phone,project.id project_id,project.title project,b.amount,b.awarded_at
                       FROM referral_bonuses b JOIN users employee ON employee.id=b.employee_id
                       JOIN leads lead ON lead.id=b.lead_id JOIN projects project ON project.id=b.project_id
                       UNION ALL
                       SELECT b.id,'Student',referrer.name,lead.name,lead.phone,project.id,project.title,b.amount,b.awarded_at
                       FROM student_referral_bonuses b JOIN leads referrer ON referrer.id=b.referrer_lead_id
                       JOIN leads lead ON lead.id=b.referred_lead_id JOIN projects project ON project.id=b.project_id
                       ORDER BY awarded_at DESC,id DESC""")

ADMISSION_STAGES=("New","Contacted","Interested","Counseling","Application Started",
                  "Documents Pending","Admitted/Enrolled","Not Proceeding")

class AdmissionUpdate(BaseModel):
    stage:Literal["New","Contacted","Interested","Counseling","Application Started",
                  "Documents Pending","Admitted/Enrolled","Not Proceeding"]
    follow_up_date:Optional[dt.date]=None
    notes:str=""

@app.get("/api/admissions")
def list_admissions(page:int=0,search:str="",school:str="",u=Depends(user)):
    with db.connect() as c:
        return q(c,"""SELECT a.id,a.school_name,a.student_name,a.phone,a.city,a.preferred_college,a.stage,
                       a.assigned_college,a.college_fee,a.fee_received,greatest(a.college_fee-a.fee_received,0) fee_balance,
                       CASE WHEN a.college_fee>0 AND a.fee_received>=a.college_fee THEN 'Received'
                            WHEN a.fee_received>0 THEN 'Partial' ELSE 'Pending' END payment_status,
                       a.follow_up_date,a.notes,a.assigned_to,u.name employee,a.created_at
                       FROM admissions a LEFT JOIN users u ON u.id=a.assigned_to
                       WHERE (cast(:scope as int) IS NULL OR a.assigned_to=:scope)
                       AND (:school='' OR a.school_name=:school)
                       AND (cast(:f as text)='' OR concat_ws(' ',a.school_name,a.student_name,a.phone,a.city,
                            a.preferred_college,a.stage,a.notes,u.name) ILIKE :pattern)
                       ORDER BY a.created_at DESC,a.id DESC LIMIT 50 OFFSET :offset""",
                 scope=scope(u),school=school,f=search,pattern=f"%{search}%",offset=max(page,0)*50)

@app.get("/api/admissions/schools")
def admission_schools(u=Depends(user)):
    with db.connect() as c:
        return q(c,"SELECT DISTINCT school_name FROM admissions WHERE cast(:scope as int) IS NULL OR assigned_to=:scope ORDER BY school_name",
                 scope=scope(u))

@app.patch("/api/admissions/{admission_id}")
def update_admission(admission_id:int,b:AdmissionUpdate,u=Depends(user)):
    with db.begin() as c:
        updated=q(c,"""UPDATE admissions SET stage=:stage,follow_up_date=:follow_up_date,notes=:notes,updated_at=now()
                       WHERE id=:id AND (cast(:scope as int) IS NULL OR assigned_to=:scope)
                       RETURNING id,school_name,student_name,stage,follow_up_date,notes""",
                  id=admission_id,scope=scope(u),**b.model_dump())
        if not updated: raise HTTPException(404,"Assigned admissions record not found")
        audit(c,u,"admission.update",new=updated[0])
    return updated[0]

class AdmissionCollegeUpdate(BaseModel):
    assigned_college:str
    college_fee:Decimal=Field(ge=0,max_digits=12,decimal_places=2)
    fee_received:Decimal=Field(ge=0,max_digits=12,decimal_places=2)

@app.patch("/api/admissions/{admission_id}/college")
def update_admission_college(admission_id:int,b:AdmissionCollegeUpdate,u=Depends(boss)):
    if b.fee_received>b.college_fee:
        raise HTTPException(422,"Amount received cannot exceed the college fee")
    with db.begin() as c:
        updated=q(c,"""UPDATE admissions SET assigned_college=:college,college_fee=:fee,fee_received=:received,updated_at=now()
                       WHERE id=:id RETURNING id,student_name,assigned_college,college_fee,fee_received,
                       greatest(college_fee-fee_received,0) fee_balance""",
                  id=admission_id,college=b.assigned_college.strip(),fee=b.college_fee,received=b.fee_received)
        if not updated: raise HTTPException(404,"Admissions record not found")
        audit(c,u,"admission.college_payment",new=updated[0])
    return updated[0]
class AdmissionAssignment(BaseModel):
    assigned_to:int

@app.patch("/api/admissions/{admission_id}/assign")
def assign_admission(admission_id:int,b:AdmissionAssignment,u=Depends(boss)):
    with db.begin() as c:
        if not q(c,"SELECT id FROM users WHERE id=:id AND role='employee' AND active AND approval_status='approved'",id=b.assigned_to):
            raise HTTPException(422,"Select an active, approved employee")
        updated=q(c,"""UPDATE admissions SET assigned_to=:employee,updated_at=now()
                       WHERE id=:id RETURNING id,student_name,assigned_to""",
                  id=admission_id,employee=b.assigned_to)
        if not updated: raise HTTPException(404,"Admissions record not found")
        audit(c,u,"admission.reassign",new=updated[0])
    return updated[0]

@app.post("/api/admissions/import-xlsx")
def import_admissions_xlsx(file:UploadFile,u=Depends(boss)):
    if not file.filename or Path(file.filename).suffix.lower()!=".xlsx":
        raise HTTPException(422,"Upload an Excel .xlsx workbook")
    contents=file.file.read(10*1024*1024+1)
    if len(contents)>10*1024*1024:
        raise HTTPException(413,"Excel workbook must be smaller than 10 MB")
    try:
        workbook=load_workbook(io.BytesIO(contents),read_only=True,data_only=True)
    except (BadZipFile,InvalidFileException,KeyError,OSError):
        raise HTTPException(422,"Could not read this .xlsx workbook")
    sheet=workbook.active
    header=next(sheet.iter_rows(min_row=1,max_row=1,values_only=True),None)
    aliases={
        "school_name":{"school","schoolname","schooltitle"},
        "student_name":{"student","name","studentname","studentsname","studentfullname"},
        "phone":{"phone","number","phonenumber","mobilenumber","mobile"},
        "city":{"city","location"},
        "preferred_college":{"preferredcollege","collegepreference","collegepreferring","whichcollegepreferring","college"},
    }
    columns={}
    for index,value in enumerate(header or ()):
        normalized=re.sub(r"[^a-z0-9]","",str(value or "").lower())
        for field,names in aliases.items():
            if normalized in names and field not in columns:
                columns[field]=index
    missing=[field for field in aliases if field not in columns]
    if missing:
        workbook.close()
        raise HTTPException(422,"Workbook needs columns for school name, student name, phone, city, and preferred college")
    added=skipped=processed=0
    distribution={}
    try:
        with db.begin() as c:
            employees=q(c,"""SELECT u.id,u.name,count(a.id)::int assigned
                              FROM users u LEFT JOIN admissions a ON a.assigned_to=u.id
                              WHERE u.role='employee' AND u.active AND u.approval_status='approved'
                              GROUP BY u.id,u.name ORDER BY u.id""")
            if not employees:
                raise HTTPException(409,"Create or approve an employee account before importing admissions records")
            for row in sheet.iter_rows(min_row=2,values_only=True):
                details={field:(row[index] if field=="phone" and index<len(row) else
                                str(row[index] or "").strip() if index<len(row) else "")
                         for field,index in columns.items()}
                if not any(details.values()):
                    continue
                processed+=1
                if processed>20000:
                    raise HTTPException(413,"Excel workbook can contain at most 20,000 non-empty data rows")
                try:
                    details["phone"]=phone(details["phone"])
                except HTTPException:
                    skipped+=1
                    continue
                if not all(details.values()):
                    skipped+=1
                    continue
                employee=min(employees,key=lambda item:(item["assigned"],item["id"]))
                inserted=q(c,"""INSERT INTO admissions(school_name,student_name,phone,city,preferred_college,assigned_to)
                                VALUES(:school_name,:student_name,:phone,:city,:preferred_college,:assigned_to)
                                ON CONFLICT(phone) DO NOTHING RETURNING id""",
                           **details,assigned_to=employee["id"])
                if inserted:
                    employee["assigned"]+=1
                    distribution[employee["name"]]=distribution.get(employee["name"],0)+1
                    added+=1
                else:
                    skipped+=1
            audit(c,u,"admission.import.xlsx",new={"added":added,"skipped":skipped,"distribution":distribution})
    finally:
        workbook.close()
    return {"added":added,"skipped":skipped,"distribution":distribution}

class Call(BaseModel):
    lead_id:int; source:str; outcome:str; duration_sec:int=0; followup_date:Optional[dt.date]=None; notes:str=""
@app.post("/api/calls")
def add_call(b:Call,u=Depends(employee)):
    with db.begin() as c:
        own_lead(c,u,b.lead_id)
        q(c,"INSERT INTO calls(lead_id,user_id,source,outcome,duration_sec,followup_date,notes) VALUES(:lead_id,:uid,:source,:outcome,:duration_sec,:followup_date,:notes)",uid=u["id"],**b.model_dump())
        st="Follow-up Required" if b.followup_date else {"Interested":"Interested","Not Interested":"Not Interested","Answered":"Contacted"}.get(b.outcome)
        q(c,"UPDATE leads SET last_contacted=now(),next_followup=:f,status=CASE WHEN status='Converted' THEN status ELSE coalesce(:st,status) END WHERE id=:i",f=b.followup_date,st=st,i=b.lead_id)
        audit(c,u,"call.create",new=b.model_dump())
    return {"ok":True}

class Project(BaseModel):
    lead_id:int; title:str=Field(min_length=3); category:str=""; team_size:int=1; team_members:str=""
    total:Decimal=Field(ge=Decimal("0.04"),max_digits=12,decimal_places=2); advance:float=0
@app.post("/api/projects")
def add_project(b:Project,u=Depends(employee)):
    with db.begin() as c:
        lead=own_lead(c,u,b.lead_id)
        total=b.total.quantize(Decimal("0.01"))
        referral_bonus=REFERRAL_BONUS_AMOUNT if lead["student_referrer_id"] else Decimal("0.00")
        if referral_bonus and total<=referral_bonus:
            raise HTTPException(422,"A student-referral project must be worth more than ₹500")
        project=q(c,"""INSERT INTO projects(lead_id,submitted_by,title,category,team_size,team_members,total,
                       student_referral_bonus,advance,converted_by)
                       VALUES(:lead_id,:uid,:title,:category,:team_size,:team_members,:total,
                              :student_referral_bonus,:advance,:converted_by)
                       RETURNING id""",
                  uid=u["id"],converted_by=lead["assigned_to"] or u["id"],
                  student_referral_bonus=referral_bonus,**b.model_dump())[0]
        quarter=(total/Decimal(4)).quantize(Decimal("0.01"),rounding=ROUND_HALF_UP)
        milestone_amounts=[quarter,quarter,quarter,total-quarter*3]
        remaining_bonus=referral_bonus
        for index in range(len(milestone_amounts)-1,-1,-1):
            applied=min(milestone_amounts[index],remaining_bonus)
            milestone_amounts[index]-=applied
            remaining_bonus-=applied
        for ordinal,(name,amount) in enumerate(zip(("Advance","Paperwork","50% Code","Final Demonstration"),milestone_amounts),1):
            q(c,"""INSERT INTO project_milestones(project_id,ordinal,name,amount,status)
                   VALUES(:project,:ordinal,:name,:amount,:status)""",
              project=project["id"],ordinal=ordinal,name=name,amount=amount,
              status="Waived" if amount==0 else "Due")
        audit(c,u,"project.submit",new={**b.model_dump(),"student_referral_bonus":referral_bonus})
    return {"ok":True,"id":project["id"]}

@app.get("/api/projects")
def project_records(page:int=0,search:str="",u=Depends(user)):
    with db.connect() as c:
        rows=q(c,"""SELECT p.id,p.lead_id,l.name student,l.phone,l.college,p.title,p.category,p.team_size,p.team_members,
                       p.total,p.student_referral_bonus referral_bonus,p.total-p.student_referral_bonus net_total,
                       p.advance,paid.paid_total,greatest(p.total-p.student_referral_bonus-paid.paid_total,0) balance,
                       p.approval,p.project_status,p.github_url,
                       p.submitted_by submitted_by_id,submitter.name submitted_by,p.converted_by converted_by_id,converter.name converted_by,
                       p.developer_id,developer.name developer,p.content_writer_id,writer.name content_writer,p.created_at
                       FROM projects p JOIN leads l ON l.id=p.lead_id
                       JOIN users submitter ON submitter.id=p.submitted_by
                       LEFT JOIN LATERAL (SELECT coalesce(sum(y.amount),0) paid_total FROM payments y
                                          WHERE y.project_id=p.id AND y.status='Verified') paid ON true
                       LEFT JOIN users converter ON converter.id=p.converted_by
                       LEFT JOIN users developer ON developer.id=p.developer_id
                       LEFT JOIN users writer ON writer.id=p.content_writer_id
                       WHERE (:role='management' OR p.submitted_by=:uid OR p.converted_by=:uid
                              OR p.developer_id=:uid OR p.content_writer_id=:uid)
                       AND (:search='' OR concat_ws(' ',p.title,l.name,p.project_status,p.github_url,
                            submitter.name,converter.name,developer.name,writer.name) ILIKE :pattern)
                       ORDER BY p.created_at DESC,p.id DESC LIMIT 50 OFFSET :offset""",
                  role=u["role"],uid=u["id"],search=search,pattern=f"%{search}%",offset=max(page,0)*50)
        if not rows: return []
        milestones=q(c,"""SELECT id,project_id,ordinal,name,amount,status FROM project_milestones
                          WHERE project_id=ANY(:ids) ORDER BY project_id,ordinal""",ids=[row["id"] for row in rows])
    plans={}
    for milestone in milestones:
        plans.setdefault(milestone["project_id"],[]).append(milestone)
    for row in rows:
        row["payment_milestones"]=plans.get(row["id"],[])
        row["can_update"]=u["role"]=="management" or u["id"] in (
            row["submitted_by_id"],row["converted_by_id"],row["developer_id"],row["content_writer_id"])
        row["can_edit_github"]=u["role"]=="management" or row["developer_id"]==u["id"]
    return rows

@app.get("/api/projects/{project_id}/milestones")
def project_milestones(project_id:int,u=Depends(user)):
    with db.connect() as c:
        project=q(c,"""SELECT id FROM projects WHERE id=:id AND
                       (:role='management' OR submitted_by=:uid OR converted_by=:uid OR developer_id=:uid OR content_writer_id=:uid)""",
                  id=project_id,role=u["role"],uid=u["id"])
        if not project: raise HTTPException(404,"Project not found")
        return q(c,"SELECT id,ordinal,name,amount,status FROM project_milestones WHERE project_id=:id ORDER BY ordinal",id=project_id)

class ProjectTeam(BaseModel):
    converted_by:int
    developer_id:Optional[int]=None
    content_writer_id:Optional[int]=None

@app.patch("/api/projects/{project_id}/team")
def assign_project_team(project_id:int,b:ProjectTeam,u=Depends(boss)):
    employee_ids={b.converted_by,*[i for i in (b.developer_id,b.content_writer_id) if i is not None]}
    with db.begin() as c:
        valid=q(c,"SELECT id FROM users WHERE id=ANY(:ids) AND role='employee' AND active AND approval_status='approved'",
                ids=list(employee_ids))
        if len(valid)!=len(employee_ids): raise HTTPException(422,"Choose active, approved employees for project assignments")
        old=q(c,"SELECT converted_by,developer_id,content_writer_id FROM projects WHERE id=:id FOR UPDATE",id=project_id)
        if not old: raise HTTPException(404,"Project not found")
        updated=q(c,"""UPDATE projects SET converted_by=:converter,developer_id=:developer,content_writer_id=:writer
                       WHERE id=:id RETURNING id,converted_by,developer_id,content_writer_id""",
                  id=project_id,converter=b.converted_by,developer=b.developer_id,writer=b.content_writer_id)[0]
        audit(c,u,"project.team.assign",old=old[0],new=updated)
    return updated

class ProjectProgress(BaseModel):
    project_status:Literal["Converted","Started","Content Writing","Development","Testing","Final Demonstration","Completed","On Hold"]
    github_url:Optional[str]=None

def notify_management(c,project_id,message):
    managers=q(c,"SELECT id FROM users WHERE role='management' AND active")
    for manager in managers:
        q(c,"INSERT INTO notifications(recipient_id,project_id,message) VALUES(:recipient,:project,:message)",
          recipient=manager["id"],project=project_id,message=message)

@app.patch("/api/projects/{project_id}/progress")
def update_project_progress(project_id:int,b:ProjectProgress,u=Depends(user)):
    with db.begin() as c:
        records=q(c,"""SELECT p.id,p.title,p.project_status,p.github_url,p.developer_id
                       FROM projects p WHERE p.id=:id AND
                       (:role='management' OR p.submitted_by=:uid OR p.converted_by=:uid
                        OR p.developer_id=:uid OR p.content_writer_id=:uid) FOR UPDATE""",
                  id=project_id,role=u["role"],uid=u["id"])
        if not records: raise HTTPException(404,"Project not found or not assigned to you")
        project=records[0]
        github_url=project["github_url"]
        if "github_url" in b.model_fields_set and b.github_url is not None:
            requested=b.github_url.strip()
            if requested:
                parsed=urlparse(requested)
                if parsed.scheme!="https" or parsed.netloc.lower() not in ("github.com","www.github.com") or len(parsed.path.strip("/").split("/"))<2:
                    raise HTTPException(422,"Enter a GitHub repository URL such as https://github.com/owner/repository")
                github_url=requested
            elif u["role"]=="management":
                github_url=None
            if github_url!=project["github_url"] and u["role"]!="management" and project["developer_id"]!=u["id"]:
                raise HTTPException(403,"Only the assigned developer can add or change the GitHub link")
        q(c,"UPDATE projects SET project_status=:status,github_url=:github WHERE id=:id",
          id=project_id,status=b.project_status,github=github_url)
        if b.project_status=="Started" and project["project_status"]!="Started":
            notify_management(c,project_id,f"Work started on project '{project['title']}' (updated by {u['name']}).")
        if github_url and github_url!=project["github_url"]:
            notify_management(c,project_id,f"GitHub link added for project '{project['title']}' by {u['name']}: {github_url}")
        audit(c,u,"project.progress",old={"status":project["project_status"],"github_url":project["github_url"]},
              new={"status":b.project_status,"github_url":github_url})
    return {"ok":True,"project_status":b.project_status,"github_url":github_url}

@app.get("/api/notifications")
def project_notifications(u=Depends(boss)):
    with db.connect() as c:
        return q(c,"SELECT id,project_id,message,created_at FROM notifications WHERE recipient_id=:id AND read_at IS NULL ORDER BY created_at DESC,id DESC LIMIT 50",id=u["id"])

@app.post("/api/notifications/{notification_id}/read")
def mark_notification_read(notification_id:int,u=Depends(boss)):
    with db.begin() as c:
        marked=q(c,"UPDATE notifications SET read_at=now() WHERE id=:id AND recipient_id=:user AND read_at IS NULL RETURNING id",
                 id=notification_id,user=u["id"])
        if not marked: raise HTTPException(404,"Notification not found")
    return {"ok":True}

@app.post("/api/payments")
async def add_payment(project_id:int=Form(...),paid_on:dt.date=Form(...),amount:float=Form(...),mode:str=Form("UPI"),
                      reference:str=Form(""),milestone_id:int=Form(...),screenshot:UploadFile=File(...),u=Depends(employee)):
    image=await screenshot.read(MAX_SCREENSHOT_SIZE+1)
    if not image or len(image)>MAX_SCREENSHOT_SIZE:
        raise HTTPException(413,"Upload a screenshot smaller than 8 MB")
    if image.startswith(b"\xff\xd8\xff"):
        ext,media_type=".jpg","image/jpeg"
    elif image.startswith(b"\x89PNG\r\n\x1a\n"):
        ext,media_type=".png","image/png"
    elif len(image)>=12 and image[:4]==b"RIFF" and image[8:12]==b"WEBP":
        ext,media_type=".webp","image/webp"
    else:
        raise HTTPException(422,"Screenshot must be a JPEG, PNG, or WebP image")
    with db.connect() as c:
        project=q(c,"""SELECT id FROM projects WHERE id=:id AND
                       (submitted_by=:user OR converted_by=:user OR developer_id=:user OR content_writer_id=:user)""",
                  id=project_id,user=u["id"])
        if not project:
            raise HTTPException(404,"Project not found")
        milestone=q(c,"SELECT id,amount FROM project_milestones WHERE id=:id AND project_id=:project AND status='Due'",
                    id=milestone_id,project=project_id)
        if not milestone:
            raise HTTPException(409,"This project payment milestone is not due")
        expected=Decimal(str(milestone[0]["amount"])).quantize(Decimal("0.01"))
        if Decimal(str(amount)).quantize(Decimal("0.01"))!=expected:
            raise HTTPException(422,f"Selected milestone amount is ₹{expected}")
    evidence_path=f"{uuid.uuid4().hex}{ext}"
    (EVIDENCE_DIR/evidence_path).write_bytes(image)
    details={"project_id":project_id,"milestone_id":milestone_id,"paid_on":paid_on,"amount":str(expected),"mode":mode,"reference":reference.strip()}
    try:
        with db.begin() as c:
            q(c,"INSERT INTO payments(project_id,milestone_id,paid_on,amount,mode,reference,submitted_by,evidence_path) VALUES(:project_id,:milestone_id,:paid_on,:amount,:mode,:reference,:uid,:path)",
              uid=u["id"],path=evidence_path,**details)
            q(c,"UPDATE project_milestones SET status='Submitted' WHERE id=:id",id=milestone_id)
            audit(c,u,"payment.submit",new=details)
    except Exception:
        (EVIDENCE_DIR/evidence_path).unlink(missing_ok=True)
        raise
    return {"ok":True}

@app.get("/api/payments/{payment_id}/screenshot")
def payment_screenshot(payment_id:int,u=Depends(user)):
    with db.connect() as c:
        records=q(c,"SELECT y.evidence_path,p.submitted_by FROM payments y JOIN projects p ON p.id=y.project_id WHERE y.id=:i",i=payment_id)
    if not records or (u["role"]!="management" and records[0]["submitted_by"]!=u["id"]):
        raise HTTPException(404,"Payment screenshot not found")
    filename=records[0]["evidence_path"]
    if not filename:
        raise HTTPException(404,"No screenshot was uploaded for this payment")
    path=EVIDENCE_DIR/filename
    if not path.is_file():
        raise HTTPException(404,"Payment screenshot file is missing")
    media_type={".jpg":"image/jpeg",".png":"image/png",".webp":"image/webp"}.get(path.suffix)
    return FileResponse(path,media_type=media_type,filename=f"payment-{payment_id}{path.suffix}")
class Review(BaseModel): decision:Literal["approve","reject"]; remarks:str=""
@app.post("/api/{kind}/{i}/review")
def review(kind:Literal["projects","payments"],i:int,b:Review,u=Depends(boss)):
    ok=b.decision=="approve"
    with db.begin() as c:
        col="approval" if kind=="projects" else "status"
        r=q(c,f"SELECT * FROM {kind} WHERE id=:i AND {col}='Pending' FOR UPDATE",i=i)
        if not r: raise HTTPException(409,"Already reviewed or not found")
        if kind=="projects":
            st="Approved" if ok else "Rejected"
            q(c,"UPDATE projects SET approval=:s,reviewed_by=:u,reviewed_at=now() WHERE id=:i",s=st,u=u["id"],i=i)
            if ok:
                q(c,"UPDATE projects SET converted_by=coalesce(converted_by,submitted_by) WHERE id=:i",i=i)
                q(c,"UPDATE leads SET status='Converted' WHERE id=:l",l=r[0]["lead_id"])
                referral=q(c,"SELECT referred_by,student_referrer_id FROM leads WHERE id=:id FOR UPDATE",id=r[0]["lead_id"])[0]
                if referral["student_referrer_id"] is not None:
                    bonus=q(c,"""INSERT INTO student_referral_bonuses(referred_lead_id,project_id,referrer_lead_id,amount)
                                  VALUES(:lead,:project,:referrer,:amount)
                                  ON CONFLICT(referred_lead_id) DO NOTHING
                                  RETURNING id,referred_lead_id,project_id,referrer_lead_id,amount""",
                             lead=r[0]["lead_id"],project=i,referrer=referral["student_referrer_id"],
                             amount=r[0]["student_referral_bonus"])
                    if bonus:
                        audit(c,u,"student_referral_bonus.awarded",new=bonus[0])
                elif referral["referred_by"] is not None:
                    bonus=q(c,"""INSERT INTO referral_bonuses(lead_id,project_id,employee_id,amount)
                                  VALUES(:lead,:project,:employee,:amount)
                                  ON CONFLICT(lead_id) DO NOTHING RETURNING id,lead_id,project_id,employee_id,amount""",
                             lead=r[0]["lead_id"],project=i,employee=referral["referred_by"],
                             amount=REFERRAL_BONUS_AMOUNT)
                    if bonus:
                        audit(c,u,"referral_bonus.awarded",new=bonus[0])
        else:
            if ok and not r[0]["reference"]: raise HTTPException(422,"A transaction reference is required to verify")
            if ok and not b.remarks.strip(): raise HTTPException(422,"Note the bank or UPI credit you matched")
            st="Verified" if ok else "Rejected"
            q(c,"UPDATE payments SET status=:s,verified_by=:u,remarks=:m WHERE id=:i",s=st,u=u["id"],m=b.remarks,i=i)
            if r[0]["milestone_id"]:
                milestone_status="Received" if ok else "Due"
                q(c,"UPDATE project_milestones SET status=:status WHERE id=:id",
                  status=milestone_status,id=r[0]["milestone_id"])
        audit(c,u,f"{kind}.review",r[0],{"decision":st,"remarks":b.remarks})
    return {"ok":True}

@app.get("/api/dashboard")
def dashboard(start:dt.date,end:dt.date,u=Depends(user)):
    p=dict(s=scope(u),a=start,b=end,days=(end-start).days+1)
    calls="FROM calls c WHERE c.user_id=u.id AND c.called_at::date BETWEEN :a AND :b"
    proj="FROM projects p WHERE p.submitted_by=u.id AND p.approval='Approved' AND p.reviewed_at::date BETWEEN :a AND :b"
    with db.connect() as c:
        rows=q(c,f"""SELECT u.name employee,u.daily_target,
         (SELECT count(*) {calls}) attempted,
         (SELECT count(*) {calls} AND outcome IN('Answered','Interested','Not Interested','Call Back Requested')) answered,
         (SELECT count(DISTINCT lead_id) {calls}) unique_students,
         (SELECT count(DISTINCT lead_id) {calls} AND outcome='Interested') interested,
         (SELECT count(*) {proj}) converted,
         (SELECT coalesce(sum(total-student_referral_bonus),0) {proj}) revenue,
         (SELECT coalesce(sum(y.amount),0) FROM payments y JOIN projects p ON p.id=y.project_id WHERE p.submitted_by=u.id AND y.status='Verified' AND y.paid_on BETWEEN :a AND :b) verified_collected,
         round(100.0*(SELECT count(*) {calls})/nullif(u.daily_target*:days,0),1) call_target_pct
         FROM users u WHERE u.role='employee' AND u.active AND u.approval_status='approved' AND (cast(:s as int) IS NULL OR u.id=:s) ORDER BY converted DESC,attempted DESC""",**p)
        t=q(c,"""WITH totals AS (
         SELECT
          (SELECT count(*) FROM projects WHERE approval='Approved' AND (cast(:s as int) IS NULL OR submitted_by=:s)) converted_all_time,
          (SELECT coalesce(sum(total),0) FROM projects WHERE approval='Approved' AND (cast(:s as int) IS NULL OR submitted_by=:s)) gross_project_value_all_time,
          (SELECT coalesce(sum(student_referral_bonus),0) FROM projects WHERE approval='Approved' AND (cast(:s as int) IS NULL OR submitted_by=:s)) student_referral_credits_all_time,
          (SELECT coalesce(sum(total-student_referral_bonus),0) FROM projects WHERE approval='Approved' AND (cast(:s as int) IS NULL OR submitted_by=:s)) project_value_all_time,
          (SELECT coalesce(sum(y.amount),0) FROM payments y JOIN projects p ON p.id=y.project_id WHERE y.status='Verified' AND p.approval='Approved' AND (cast(:s as int) IS NULL OR p.submitted_by=:s)) verified_collected_all_time,
          (SELECT count(*) FROM leads WHERE next_followup<=current_date AND status<>'Converted' AND (cast(:s as int) IS NULL OR assigned_to=:s)) followups_due
         )
         SELECT *,greatest(project_value_all_time-verified_collected_all_time,0) outstanding FROM totals""",s=p["s"])[0]
        notifications=[]
        if u["role"]=="management" and start==end and end==dt.date.today():
            notifications=[{"employee":r["employee"],"attempted":int(r["attempted"]),"required":int(r["daily_target"]),
                            "message":f'{r["employee"]} has made {int(r["attempted"])} calls today; target is {int(r["daily_target"])}.'}
                           for r in rows if int(r["attempted"])<int(r["daily_target"])]
        return {"totals":t,"rows":rows,"notifications":notifications}

def excel_value(value):
    if isinstance(value,dt.datetime) and value.tzinfo:
        return value.replace(tzinfo=None)
    if isinstance(value,str) and value.lstrip().startswith(("=","+","-","@")):
        return "'"+value
    if hasattr(value,"as_tuple"):
        return float(value)
    return value

def add_report_sheet(workbook,title,columns,rows):
    sheet=workbook.create_sheet(title)
    sheet.append(columns)
    for row in rows:
        sheet.append([excel_value(row.get(column)) for column in columns])
    sheet.freeze_panes="A2"
    if sheet.max_row>1:
        sheet.auto_filter.ref=sheet.dimensions

@app.get("/api/reports/management.xlsx")
def management_report(start:dt.date,end:dt.date,u=Depends(boss)):
    if end<start:
        raise HTTPException(422,"End date must be on or after start date")
    report=dashboard(start,end,u)
    with db.connect() as c:
        leads=q(c,"""SELECT l.id,l.name,l.phone,l.college,l.department,l.academic_year,l.interest,l.source,l.status,
                    employee.name employee,referrer.name referral_by,student_referrer.name student_referral_by,
                    l.created_at,l.last_contacted,l.next_followup
                    FROM leads l LEFT JOIN users employee ON employee.id=l.assigned_to
                    LEFT JOIN users referrer ON referrer.id=l.referred_by
                    LEFT JOIN leads student_referrer ON student_referrer.id=l.student_referrer_id
                    WHERE l.created_at::date BETWEEN :a AND :b ORDER BY l.id""",a=start,b=end)
        calls=q(c,"""SELECT c.id,l.name student,l.phone,u.name employee,c.called_at,c.source,c.outcome,
                    c.duration_sec,c.followup_date,c.verification,c.notes
                    FROM calls c JOIN leads l ON l.id=c.lead_id JOIN users u ON u.id=c.user_id
                    WHERE c.called_at::date BETWEEN :a AND :b ORDER BY c.called_at,c.id""",a=start,b=end)
        projects=q(c,"""SELECT p.id,l.name student,l.college,p.title,p.category,p.team_size,p.team_members,
                       p.total gross_total,p.student_referral_bonus referral_bonus,
                       p.total-p.student_referral_bonus net_total,p.advance,
                       coalesce((SELECT sum(y.amount) FROM payments y
                                 WHERE y.project_id=p.id AND y.status='Verified'),0) paid_total,
                       greatest(p.total-p.student_referral_bonus-coalesce(
                         (SELECT sum(y.amount) FROM payments y
                          WHERE y.project_id=p.id AND y.status='Verified'),0),0) balance,
                       p.approval,p.project_status,p.github_url,
                       u.name submitted_by,converter.name converted_by,developer.name developer,writer.name content_writer,
                       p.created_at,p.reviewed_at
                       FROM projects p JOIN leads l ON l.id=p.lead_id JOIN users u ON u.id=p.submitted_by
                       LEFT JOIN users converter ON converter.id=p.converted_by
                       LEFT JOIN users developer ON developer.id=p.developer_id
                       LEFT JOIN users writer ON writer.id=p.content_writer_id
                       WHERE p.created_at::date BETWEEN :a AND :b ORDER BY p.created_at,p.id""",a=start,b=end)
        milestones=q(c,"""SELECT m.id,m.project_id,p.title project,m.ordinal,m.name milestone,m.amount,m.status,
                        l.name student,developer.name developer
                        FROM project_milestones m JOIN projects p ON p.id=m.project_id
                        JOIN leads l ON l.id=p.lead_id LEFT JOIN users developer ON developer.id=p.developer_id
                        WHERE p.created_at::date BETWEEN :a AND :b ORDER BY p.id,m.ordinal""",a=start,b=end)
        payments=q(c,"""SELECT y.id,y.project_id,l.name student,m.name milestone,y.paid_on,y.amount,y.mode,y.reference,
                       p.total gross_total,p.student_referral_bonus referral_bonus,
                       p.total-p.student_referral_bonus net_total,
                       coalesce((SELECT sum(verified.amount) FROM payments verified
                                 WHERE verified.project_id=p.id AND verified.status='Verified'),0) paid_total,
                       greatest(p.total-p.student_referral_bonus-coalesce(
                         (SELECT sum(verified.amount) FROM payments verified
                          WHERE verified.project_id=p.id AND verified.status='Verified'),0),0) balance,
                       u.name submitted_by,y.status,y.remarks,(y.evidence_path IS NOT NULL) has_screenshot
                       FROM payments y JOIN projects p ON p.id=y.project_id LEFT JOIN project_milestones m ON m.id=y.milestone_id
                       JOIN leads l ON l.id=p.lead_id
                       JOIN users u ON u.id=y.submitted_by WHERE y.paid_on BETWEEN :a AND :b ORDER BY y.paid_on,y.id""",
                   a=start,b=end)
        admissions=q(c,"""SELECT a.id,a.school_name,a.student_name,a.phone,a.city,a.preferred_college,a.assigned_college,
                          a.stage,a.college_fee,a.fee_received,greatest(a.college_fee-a.fee_received,0) fee_balance,
                          CASE WHEN a.college_fee>0 AND a.fee_received>=a.college_fee THEN 'Received'
                               WHEN a.fee_received>0 THEN 'Partial' ELSE 'Pending' END payment_status,
                          employee.name employee,a.follow_up_date,a.created_at
                          FROM admissions a LEFT JOIN users employee ON employee.id=a.assigned_to
                          WHERE a.created_at::date BETWEEN :a AND :b ORDER BY a.school_name,a.student_name""",a=start,b=end)
        referral_bonuses=q(c,"""SELECT b.id,'Employee' referrer_type,b.awarded_at,employee.name referrer,
                               lead.name referred_student,lead.phone,project.title project,b.amount
                               FROM referral_bonuses b JOIN users employee ON employee.id=b.employee_id
                               JOIN leads lead ON lead.id=b.lead_id JOIN projects project ON project.id=b.project_id
                               WHERE b.awarded_at::date BETWEEN :a AND :b
                               UNION ALL
                               SELECT b.id,'Student',b.awarded_at,referrer.name,lead.name,lead.phone,project.title,b.amount
                               FROM student_referral_bonuses b JOIN leads referrer ON referrer.id=b.referrer_lead_id
                               JOIN leads lead ON lead.id=b.referred_lead_id
                               JOIN projects project ON project.id=b.project_id
                               WHERE b.awarded_at::date BETWEEN :a AND :b
                               ORDER BY awarded_at,id""",a=start,b=end)
    attendance=attendance_report_data(start,end)
    report["totals"]["referral_bonuses_awarded"]=sum(
        (row["amount"] for row in referral_bonuses),Decimal("0.00"))
    workbook=Workbook()
    summary=workbook.active
    summary.title="Summary"
    summary.append(["Management CRM Report"])
    summary.append(["Start date",start])
    summary.append(["End date",end])
    summary.append([])
    summary.append(["Metric","Value"])
    for metric,value in report["totals"].items():
        summary.append([metric.replace("_"," ").title(),excel_value(value)])
    summary.freeze_panes="A6"
    add_report_sheet(workbook,"Employee Performance",
                     ["employee","daily_target","attempted","answered","unique_students","interested",
                      "converted","revenue","verified_collected","call_target_pct"],report["rows"])
    add_report_sheet(workbook,"Leads",
                     ["id","name","phone","college","department","academic_year","interest","source",
                      "status","employee","referral_by","student_referral_by","created_at","last_contacted","next_followup"],leads)
    add_report_sheet(workbook,"Calls",
                     ["id","student","phone","employee","called_at","source","outcome","duration_sec",
                      "followup_date","verification","notes"],calls)
    add_report_sheet(workbook,"Projects",
                     ["id","student","college","title","category","team_size","team_members","gross_total",
                      "referral_bonus","net_total","advance","paid_total","balance","approval",
                      "project_status","converted_by","developer","content_writer",
                      "github_url","submitted_by","created_at","reviewed_at"],projects)
    add_report_sheet(workbook,"Project Milestones",
                     ["project_id","project","ordinal","milestone","amount","status","student","developer"],milestones)
    add_report_sheet(workbook,"Payments",
                     ["id","project_id","student","milestone","paid_on","amount","mode","reference","submitted_by",
                      "gross_total","referral_bonus","net_total","paid_total","balance",
                      "status","remarks","has_screenshot"],payments)
    add_report_sheet(workbook,"Admissions",
                     ["id","school_name","student_name","phone","city","preferred_college","assigned_college",
                      "stage","college_fee","fee_received","fee_balance","payment_status","employee",
                      "follow_up_date","created_at"],admissions)
    add_report_sheet(workbook,"Referral Bonuses",
                     ["id","referrer_type","awarded_at","referrer","referred_student","phone","project","amount"],referral_bonuses)
    add_report_sheet(workbook,"Attendance Summary",
                     ["employee","sessions","active_sessions","first_login","last_logout","elapsed_seconds",
                      "break_seconds","working_seconds"],attendance["employees"])
    add_report_sheet(workbook,"Attendance Sessions",
                     ["session_id","employee","login_at","logout_at","last_seen_at","status","elapsed_seconds",
                      "break_seconds","working_seconds"],attendance["sessions"])
    output=io.BytesIO()
    workbook.save(output)
    output.seek(0)
    filename=f"csl-management-report-{start}-to-{end}.xlsx"
    return StreamingResponse(output,media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition":f'attachment; filename="{filename}"'})

if os.path.isdir("static"):
    @app.get("/admin")
    @app.get("/employees")
    def auth_landing_page():
        return FileResponse("static/index.html")
    app.mount("/",StaticFiles(directory="static",html=True))
