# test_write.py
from db.db import connection
from db.repository import write_batch

batch = {
    "events": 1,
    "publications": [{"id_pub": "TEST_PUB_1", "source": "FACEBOOK", "descriptions": "Post de test", "deleted": False}],
    "comments": [{"id_com": "TEST_COM_1", "id_pub": "TEST_PUB_1", "author": "Test (U1)", "contenu": "Commentaire de test", "deleted": False}],
    "reactions": [],
}

with connection() as conn:
    counts = write_batch(conn, batch)
    conn.commit()
print(counts)