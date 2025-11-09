import streamlit as st
import os
from elasticsearch import Elasticsearch
from elasticsearch.exceptions import ConnectionError, SSLError
from sentence_transformers import SentenceTransformer

# --- CONFIGURATION ---
indexName = "all_products"
# **CRITICAL:** Use your correct absolute Windows path here. 
CERT_PATH = "C:/Users/Shaikh Maaz/Semantic_Search/elasticsearch-9.1.4-windows-x86_64/elasticsearch-9.1.4/config/certs/http_ca.crt"

ES_HOST = "https://localhost:9200"
ES_USER = "elastic"
ES_PASS = "G=cCQiAZ3cba9pfF3auU"

# --- ELASTICSEARCH CLIENT INITIALIZATION ---
es = None

@st.cache_resource
def get_elasticsearch_client():
    global es
    if es is not None:
        return es

    # 1. Check if the certificate file exists
    if not os.path.exists(CERT_PATH):
        st.error(f"FATAL ERROR: Certificate file not found at: {CERT_PATH}")
        return None

    try:
        es_client = Elasticsearch(
            hosts=[ES_HOST],
            basic_auth=(ES_USER, ES_PASS),
            ca_certs=CERT_PATH,
        )

        if es_client.ping():
            st.success("Successfully connected to Elasticsearch!")
            return es_client
        else:
            st.error("Oops!! Failed to ping Elasticsearch!")
            return None

    except ConnectionError as e:
        st.error(f"FATAL ERROR: Cannot connect to Elasticsearch. Is the server running? ({ES_HOST})")
        st.code(f"Details: {e}")
        return None
    except SSLError as e:
        st.error("FATAL ERROR: SSL Certificate Error. Is your ca_certs path correct?")
        st.code(f"Details: {e}")
        return None
    except Exception as e:
        st.error(f"FATAL ERROR: An unexpected error occurred during connection: {type(e).__name__}")
        st.code(f"Details: {e}")
        return None

# Get the client instance
es = get_elasticsearch_client()

# --- SEARCH FUNCTION ---
@st.cache_resource
def get_sentence_model():
    # Cache the model so it only loads once
    return SentenceTransformer('all-mpnet-base-v2')

def search(input_keyword, es_client):
    if es_client is None:
        return []

    model = get_sentence_model()
    vector_of_input_keyword = model.encode(input_keyword)

    query_body = {
        "size": 10,  # same as k
        "_source": ["ProductName", "Description"],
        "query": {
            "script_score": {
                "query": {"match_all": {}},
                "script": {
                    "source": "cosineSimilarity(params.query_vector, 'DescriptionVector') + 1.0",
                    "params": {"query_vector": vector_of_input_keyword}
                }
            }
        }
    }

    try:
        res = es_client.search(index=indexName, body=query_body)
        return res["hits"]["hits"]
    except Exception as e:
        st.error(f"Search query failed: {e}")
        return []
def main():
    st.title("Search Myntra Fashion Products")
    if es is not None:
        search_query = st.text_input("Enter your search query")
        if st.button("Search"):
            if search_query:
                results = search(search_query, es)
                st.subheader(f"Search Results for '{search_query}'")
                for result in results:
                    with st.container():
                        if '_source' in result:
                            try:
                                st.header(f"{result['_source']['ProductName']}")
                                st.write(f"Description: {result['_source']['Description']}")
                            except KeyError as e:
                                st.warning(f"Missing field in result source: {e}")
                            st.divider()
    else:
        st.warning("Application disabled due to failed Elasticsearch connection.")
        st.stop()

if __name__ == "__main__":
    main()
