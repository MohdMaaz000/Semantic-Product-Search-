from app_backend import load_settings, get_es_client

settings = load_settings()
es = get_es_client(settings)
index = settings['app']['index_name']

# Check all sources in detail
print("=== FULL SOURCE DISTRIBUTION ===")
results = es.search(index=index, size=1000, _source=['source'])
sources = {}
for hit in results['hits']['hits']:
    src = hit['_source'].get('source', 'unknown')
    sources[src] = sources.get(src, 0) + 1

for src in sorted(sources.keys()):
    print(f"  {src}: {sources[src]} docs")

print(f"\nTotal: {sum(sources.values())} docs\n")

# Now test a vector search for "mobile"
print("=== VECTOR SEARCH: 'mobile' ===")
from sentence_transformers import SentenceTransformer
model = SentenceTransformer('sentence-transformers/all-mpnet-base-v2')
query_embedding = model.encode('mobile', normalize_embeddings=True).tolist()

results = es.search(index=index, size=5, body={
    'query': {
        'script_score': {
            'query': {'match_all': {}},
            'script': {
                'source': 'cosineSimilarity(params.query_vector, "DescriptionVector") + 1.0',
                'params': {'query_vector': query_embedding}
            }
        }
    },
    '_source': ['source', 'ProductName', 'Name', 'Description', 'Details']
})

print("Top 5 results for 'mobile':")
for i, hit in enumerate(results['hits']['hits'], 1):
    src = hit['_source']
    source = src.get('source', '?')
    name = src.get('ProductName') or src.get('Name') or 'N/A'
    desc = (src.get('Description') or src.get('Details') or '')[:50]
    score = hit['_score']
    print(f"{i}. [{score:.2f}] [{source}] {name[:50]} | {desc}")
