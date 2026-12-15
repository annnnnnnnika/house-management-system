USER = "SELECT id, email, password_hash, active FROM app_user WHERE id = :id"
USER_EMAIL = "SELECT id, email, password_hash, active FROM app_user WHERE email = :email"
USER_ADD = "INSERT INTO app_user(id,email,password_hash,active) VALUES (:id,:email,:hash,:active)"
LOCK_USER = "SELECT id FROM app_user WHERE id = :id FOR UPDATE"
LOCK_HOUSE = "SELECT id FROM house WHERE id = :id FOR UPDATE"
ACCOUNT = "SELECT id, house_id, unit_id, number, closed_at FROM account WHERE id = :id"
ACCOUNT_LOCK = ACCOUNT + " FOR UPDATE"
ROLE = """
SELECT 1 FROM staff_grant WHERE user_id = :user_id AND house_id = :house_id
AND role = :role AND revoked_at IS NULL
"""
HOUSE_MEMBERSHIP = """
SELECT 1 FROM membership m JOIN account a ON a.id = m.account_id
WHERE m.user_id = :user_id AND a.house_id = :house_id
AND m.revoked_at IS NULL AND a.closed_at IS NULL LIMIT 1
"""
MEMBERSHIP = "SELECT * FROM membership WHERE id = :id"
MEMBERSHIPS = "SELECT * FROM membership WHERE user_id = :user_id"
MEMBERSHIP_SAVE = """
INSERT INTO membership(id,user_id,account_id,created_at,revoked_at)
VALUES (:id,:user_id,:account_id,:created_at,:revoked_at)
ON CONFLICT(id) DO UPDATE SET revoked_at=EXCLUDED.revoked_at
"""
INVITATION_HASH = "SELECT * FROM invitation WHERE token_hash = :token_hash"
INVITATION_UNUSED = """
SELECT * FROM invitation WHERE account_id = :account_id AND email = :email
AND used_at IS NULL AND revoked_at IS NULL
"""
INVITATION_SAVE = """
INSERT INTO invitation(id,account_id,email,token_hash,expires_at,used_at,revoked_at)
VALUES (:id,:account_id,:email,:token_hash,:expires_at,:used_at,:revoked_at)
ON CONFLICT(id) DO UPDATE SET used_at=EXCLUDED.used_at,revoked_at=EXCLUDED.revoked_at
"""
CHARGE = "SELECT * FROM charge WHERE id = :id"
CHARGE_LOCK = CHARGE + " FOR UPDATE"
CHARGES = "SELECT * FROM charge WHERE account_id = :account_id ORDER BY period DESC"
CHARGE_LINES = "SELECT * FROM charge_line WHERE charge_id = ANY(:ids) ORDER BY charge_id,position"
CHARGE_SAVE = """
INSERT INTO charge(id,account_id,period,status,total_minor,version)
VALUES (:id,:account_id,:period,:status,:total,:version)
ON CONFLICT(id) DO UPDATE SET status=EXCLUDED.status,
total_minor=EXCLUDED.total_minor,version=EXCLUDED.version
"""
CHARGE_LINES_CLEAR = "DELETE FROM charge_line WHERE charge_id = :id"
CHARGE_LINE_ADD = """
INSERT INTO charge_line(id,charge_id,name,normalized_name,position,amount_minor)
VALUES (:id,:charge_id,:name,:normalized,:position,:amount)
"""
PAYMENT = "SELECT * FROM payment WHERE id = :id"
PAYMENT_LOCK = PAYMENT + " FOR UPDATE"
PENDING_PAYMENT = "SELECT * FROM payment WHERE charge_id = :charge_id AND status='pending'"
PENDING_PAYMENT_LOCK = PENDING_PAYMENT + " FOR UPDATE"
PAYMENT_SAVE = """
INSERT INTO payment(id,charge_id,actor_id,amount_minor,created_at,status,reason,resolved_at,version)
VALUES (:id,:charge_id,:actor_id,:amount,:created_at,:status,:reason,:resolved_at,:version)
ON CONFLICT(id) DO UPDATE SET status=EXCLUDED.status,reason=EXCLUDED.reason,
resolved_at=EXCLUDED.resolved_at,version=EXCLUDED.version
"""
REPORT = "SELECT * FROM report WHERE id = :id"
REPORTS = """
SELECT * FROM report WHERE house_id = :house_id
AND (CAST(:period AS date) IS NULL OR period = CAST(:period AS date))
"""
EXPENSES = "SELECT * FROM expense WHERE report_id = ANY(:ids) ORDER BY report_id,position"
REPORT_SAVE = """
INSERT INTO report(id,house_id,period,revision,previous_report_id,replacement_reason,
                   version,status,published_at)
VALUES (:id,:house_id,:period,:revision,:previous_report_id,:replacement_reason,
        :version,:status,CASE WHEN :status = 'draft' THEN NULL ELSE now() END)
ON CONFLICT(id) DO UPDATE SET version=EXCLUDED.version,status=EXCLUDED.status,
published_at=COALESCE(report.published_at,EXCLUDED.published_at)
"""
EXPENSES_CLEAR = "DELETE FROM expense WHERE report_id = :id"
EXPENSE_ADD = """
INSERT INTO expense(id,report_id,category,normalized_category,explanation,position,amount_minor)
VALUES (:id,:report_id,:category,:normalized,:explanation,:position,:amount)
"""
ANNOUNCEMENT = "SELECT * FROM announcement WHERE id = :id"
ANNOUNCEMENTS = "SELECT * FROM announcement WHERE house_id = :house_id"
ANNOUNCEMENT_SAVE = """
INSERT INTO announcement(id,house_id,title,body,version,status,published_at,archived_at)
VALUES (:id,:house_id,:title,:body,:version,:status,:published_at,:archived_at)
ON CONFLICT(id) DO UPDATE SET title=EXCLUDED.title,body=EXCLUDED.body,version=EXCLUDED.version,
status=EXCLUDED.status,published_at=EXCLUDED.published_at,archived_at=EXCLUDED.archived_at
"""
RECEIPT_LOCK = "SELECT pg_advisory_xact_lock(hashtextextended(:scope, 0))"
RECEIPT = """
SELECT * FROM idempotency_record WHERE actor_id=:actor_id AND operation=:operation AND key=:key
"""
RECEIPT_SAVE = """
INSERT INTO idempotency_record(actor_id,operation,key,fingerprint,expires_at,result_type,result)
VALUES (:actor_id,:operation,:key,:fingerprint,:expires_at,:kind,CAST(:result AS jsonb))
ON CONFLICT(actor_id,operation,key) DO UPDATE SET fingerprint=EXCLUDED.fingerprint,
expires_at=EXCLUDED.expires_at,result_type=EXCLUDED.result_type,result=EXCLUDED.result
"""
AUDIT_ADD = """
INSERT INTO audit_log(id,actor_id,action,resource_id,created_at,request_id)
VALUES (:id,:actor_id,:action,:resource_id,:time,:request_id)
"""
OUTBOX_ADD = """
INSERT INTO outbox(id,aggregate_id,aggregate_version,event_type,schema_version,payload)
VALUES (:id,:aggregate_id,:version,:kind,:schema_version,CAST(:payload AS jsonb))
"""

ACCOUNT_PAYMENTS = """
SELECT p.* FROM payment p JOIN charge c ON c.id=p.charge_id
WHERE c.account_id=:account_id AND (CAST(:period AS date) IS NULL OR c.period=CAST(:period AS date))
ORDER BY p.created_at DESC,p.id DESC
"""
