import os
import asyncio
import chromadb
from rag_indexer import RAGIndexer
from dotenv import load_dotenv

async def test_multi_db_search():
    load_dotenv()
    
    db_paths_str = os.getenv("RAG_DB_PATHS", "")
    if db_paths_str:
        DB_PATHS = [p.strip() for p in db_paths_str.split(",")]
    else:
        DB_PATHS = [os.path.join(os.path.dirname(__file__), "db")]

    print(f"--- Diagnóstico de Multi-DB ---")
    print(f"Bancos de dados configurados: {len(DB_PATHS)}")
    
    indexers = []
    for path in DB_PATHS:
        print(f"Carregando: {path}...", end=" ", flush=True)
        try:
            # Let's see what collections exist first
            temp_client = chromadb.PersistentClient(path=path)
            collections = temp_client.list_collections()
            col_names = [c.name for c in collections]
            
            idx = RAGIndexer(db_path=path)
            indexers.append(idx)
            count = idx.collection.count()
            print(f"OK | Col: {idx.collection.name} | Total: {count} documentos")
            if count == 0 and col_names:
                print(f"      AVISO: Esta coleção está vazia, mas existem outras: {col_names}")
        except Exception as e:
            print(f"ERRO: {e}")

    queries = ["C++", "Blender", "Vulkan", "SDL", "DOD Performance"]
    
    for query in queries:
        print(f"\n{'='*20} Testando Busca: '{query}' {'='*20}")
        
        for i, idx in enumerate(indexers):
            print(f"\nBanco {i+1}: {idx.db_path}")
            try:
                results = idx.search(query, n_results=3)
                if results and results.get('documents') and len(results['documents']) > 0 and results['documents'][0]:
                    for j, doc in enumerate(results['documents'][0]):
                        source = results['metadatas'][0][j].get('source', 'Desconhecido')
                        print(f"  [{j+1}] Fonte: {source}")
                        snippet = doc.strip()[:150].replace('\n', ' ')
                        print(f"      Snippet: {snippet}...")
                else:
                    print("  Nenhum resultado.")
            except Exception as e:
                print(f"  Erro ao buscar: {e}")

if __name__ == "__main__":
    asyncio.run(test_multi_db_search())
