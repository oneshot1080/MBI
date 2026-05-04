
import hashlib
import time

def get_fingerprint(topic, cve_id, affected_products, malware_names, window):
    entities = sorted(affected_products) + sorted(malware_names)
    entity_str = ",".join(entities) if entities else "na"
    return f"{topic}|{cve_id}|{entity_str}|{window}"

# Dữ liệu giả lập
topic = "vulnerability"
cve_id = "na"
window = "2026_W17"

# Case 1: Firefox
products_1 = ["Firefox"]
malware_1 = []
fp1 = get_fingerprint(topic, cve_id, products_1, malware_1, window)
id1 = hashlib.md5(fp1.encode()).hexdigest()

# Case 2: Zealot (GCP)
products_2 = ["Google Cloud Platform (GCP)", "BigQuery"]
malware_2 = []
fp2 = get_fingerprint(topic, cve_id, products_2, malware_2, window)
id2 = hashlib.md5(fp2.encode()).hexdigest()

print(f"Fingerprint 1: {fp1} -> ID: {id1}")
print(f"Fingerprint 2: {fp2} -> ID: {id2}")

if id1 != id2:
    print("SUCCESS: IDs are different!")
else:
    print("FAILURE: IDs are still the same!")
