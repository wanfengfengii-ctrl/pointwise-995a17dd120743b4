import json

from proof.quality import GrayProof, validate_proof_counts


def initialize_proofs(db):
    with db:
        db.execute('''CREATE TABLE IF NOT EXISTS frame_proofs (
            frame_id TEXT PRIMARY KEY REFERENCES shot_receipts(frame_id),
            counts TEXT NOT NULL,
            minimum INTEGER NOT NULL,
            maximum INTEGER NOT NULL
        )''')


def find_frame_proof(db, frame_id):
    row = db.execute('SELECT counts, minimum, maximum FROM frame_proofs WHERE frame_id = ?', (frame_id,)).fetchone()
    if row is None:
        return None
    return GrayProof(tuple(json.loads(row['counts'])), row['minimum'], row['maximum'])


def save_frame_proof(db, frame_id, proof):
    with db:
        db.execute('INSERT OR IGNORE INTO frame_proofs VALUES (?, ?, ?, ?)',
                   (frame_id, json.dumps(proof.counts), proof.minimum, proof.maximum))
        saved = find_frame_proof(db, frame_id)
        if saved != proof:
            raise ValueError('原片已有不同的持久校样')
    return saved


def get_confirmed_proof(db, receipt):
    frame = receipt.frame
    evidence = validate_proof_counts(frame.width, frame.height, receipt.counts)
    saved = find_frame_proof(db, frame.frame_id)
    if saved is None:
        return save_frame_proof(db, frame.frame_id, evidence)
    if saved != evidence:
        raise ValueError('原片校样与实拍回报不符')
    return saved
