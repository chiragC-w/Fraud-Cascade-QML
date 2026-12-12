"""CSV ingestion without model execution; labels are stored separately."""
import csv
import hashlib
import json
import time
import uuid
from pydantic import ValidationError

from src.serve.schemas import Transaction

FEATURES = ['Time', *[f'V{i}' for i in range(1,29)], 'Amount']


def ingest(path, store, owner, data_type, dataset_id, digest, max_rows=300000):
    seen, feature_labels, client_ids = set(), {}, set()
    duplicate_count = feature_duplicates = conflicts = count = 0
    preview = []
    with path.open('r',encoding='utf-8-sig',newline='') as stream, store.connect() as db:
        reader = csv.DictReader(stream, strict=True)
        columns = reader.fieldnames
        if not columns or len(columns)!=len(set(columns)) or not set(FEATURES)<=set(columns) or set(columns)-set(FEATURES)-{'Class','transaction_id'}:
            raise ValueError('Expected Time, V1..V28, Amount; optional Class and transaction_id only')
        db.execute('INSERT INTO datasets VALUES(?,?,?,?,?,?,?,?,?)',
                   (dataset_id,owner,data_type,digest,0,0,0,0,time.time()))
        for count,row in enumerate(reader,1):
            if count>max_rows:
                raise ValueError('Row limit exceeded')
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f'Row {count}: incorrect column count')
            try:
                item = Transaction(Time=float(row['Time']),Amount=float(row['Amount']),
                                   V=[float(row[f'V{i}']) for i in range(1,29)],
                                   transaction_id=row.get('transaction_id'))
                label = None
                if 'Class' in row:
                    value = float(row['Class'])
                    if value not in (0.,1.):
                        raise ValueError('Class must be 0 or 1')
                    label = int(value)
            except (ValueError,ValidationError):
                raise ValueError(f'Row {count}: invalid numeric value, identifier or label') from None
            if item.transaction_id:
                if item.transaction_id in client_ids:
                    raise ValueError(f'Row {count}: duplicate transaction_id')
                client_ids.add(item.transaction_id)
            payload = item.model_dump(exclude={'transaction_id'})
            encoded = json.dumps(payload,sort_keys=True)
            feature_hash = hashlib.sha256(encoded.encode()).hexdigest()
            row_hash = hashlib.sha256((encoded+str(label)).encode()).hexdigest()
            duplicate_count += row_hash in seen
            seen.add(row_hash)
            if feature_hash in feature_labels:
                feature_duplicates += 1
                conflicts += feature_labels[feature_hash] != label
            else:
                feature_labels[feature_hash] = label
            identity = uuid.uuid4().hex
            db.execute('INSERT INTO transactions(id,owner,dataset_id,row_number,client_id,features,label) VALUES(?,?,?,?,?,?,?)',
                       (identity,owner,dataset_id,count,item.transaction_id,encoded,label))
            if len(preview)<5:
                preview.append({'transaction_id':identity,'features':payload,'label':label})
        if count==0:
            raise ValueError('CSV has no data rows')
        db.execute('UPDATE datasets SET rows=?,duplicates=?,feature_duplicates=?,label_conflicts=? WHERE id=?',
                   (count,duplicate_count,feature_duplicates,conflicts,dataset_id))
        store.audit(db,owner,'dataset_uploaded',dataset_id,{'sha256':digest,'rows':count,'data_type':data_type})
    return {'dataset_id':dataset_id,'sha256':digest,'rows':count,'duplicate_rows':duplicate_count,
            'feature_duplicates':feature_duplicates,'label_conflicts':conflicts,'data_type':data_type,
            'provenance':'uploader declaration; not independently verified','preview':preview}
