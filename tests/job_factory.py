from app import db


def insert_job(c, **kw):
    row = {"id": "x:1", "source": "x", "url": "https://jobs.example/1", "title": "Image Processing Engineer",
           "company": "Bosch", "found_at": db.now_iso(), "category": "job", "status": "new"}
    row.update(kw)
    c.execute(f"INSERT INTO jobs ({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values()))
    return row["id"]
