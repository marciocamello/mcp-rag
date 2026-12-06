import os
import json
import logging
from datetime import datetime
import chromadb
from chromadb.utils import embedding_functions

# Importers for specific file types
from pypdf import PdfReader
from PIL import Image
import pytesseract
from bs4 import BeautifulSoup

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

BASE_DIR = os.path.dirname(__file__)
DB_DIR = os.path.join(BASE_DIR, "db")
DEFAULT_DOCS_DIR = os.path.join(BASE_DIR, "docs")
INDEX_STATE_FILE = os.path.join(DB_DIR, "index_state.json")

class RAGIndexer:
    def __init__(self, db_path=None, collection_name="mcp_knowledge"):
        self.db_path = db_path or os.path.join(os.path.dirname(__file__), "db")
        os.makedirs(self.db_path, exist_ok=True)
        self.index_state_file = os.path.join(self.db_path, "index_state.json")
        
        self.chroma_client = chromadb.PersistentClient(path=self.db_path)
        
        # Use sentence-transformers for local embeddings
        self.embedding_function = embedding_functions.SentenceTransformerEmbeddingFunction(model_name="all-MiniLM-L6-v2")
        self.collection = self.chroma_client.get_or_create_collection(
            name=collection_name,
            embedding_function=self.embedding_function
        )
        
        self.index_state = self._load_index_state()

    def _load_index_state(self):
        """Loads the incremental indexing state."""
        if os.path.exists(self.index_state_file):
            try:
                with open(self.index_state_file, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                logging.error(f"Failed to load index state: {e}")
        return {}

    def _save_index_state(self):
        """Saves the incremental indexing state to disk."""
        os.makedirs(self.db_path, exist_ok=True)
        try:
            with open(self.index_state_file, "w", encoding="utf-8") as f:
                json.dump(self.index_state, f, indent=4)
        except Exception as e:
            logging.error(f"Failed to save index state: {e}")

    def _extract_text_from_pdf(self, file_path):
        text = ""
        try:
            reader = PdfReader(file_path)
            for page in reader.pages:
                extracted = page.extract_text()
                if extracted:
                    text += extracted + "\n"
        except Exception as e:
            logging.error(f"Error reading PDF {file_path}: {e}")
        return text
        
    def _extract_text_from_image(self, file_path):
        text = ""
        try:
            img = Image.open(file_path)
            text = pytesseract.image_to_string(img)
            if not text.strip():
                logging.warning(f"OCR found no text in image {file_path}. Is Tesseract installed?")
        except Exception as e:
            logging.error(f"Error reading image {file_path} via OCR: {e}")
        return text

    def _extract_text_from_html(self, file_path):
        text = ""
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                html_content = f.read()
                
            soup = BeautifulSoup(html_content, 'html.parser')
            # Remove script and style elements
            for script_or_style in soup(["script", "style"]):
                script_or_style.extract()
            # Extract text
            text = soup.get_text(separator="\n")
            # Collapse spaces
            lines = (line.strip() for line in text.splitlines())
            chunks = (phrase.strip() for line in lines for phrase in line.split("  "))
            text = '\n'.join(chunk for chunk in chunks if chunk)
            
        except Exception as e:
            logging.error(f"Error reading HTML {file_path}: {e}")
        return text

    def extract_text_from_file(self, file_path):
        """Dispatches extracting logic based on file extension."""
        ext = os.path.splitext(file_path)[1].lower()
        
        if ext == ".pdf":
            return self._extract_text_from_pdf(file_path)
        elif ext in [".png", ".jpg", ".jpeg", ".bmp"]:
            return self._extract_text_from_image(file_path)
        elif ext in [".html", ".htm"]:
            return self._extract_text_from_html(file_path)
        elif ext in [".md", ".txt", ".cpp", ".h", ".cs", ".py", ".json"]:
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    return f.read()
            except UnicodeDecodeError:
                # Fallback to general read
                with open(file_path, "r", encoding="latin-1") as f:
                    return f.read()
            except Exception as e:
                logging.error(f"Error reading text file {file_path}: {e}")
                return ""
        else:
            logging.warning(f"Unsupported file type for extraction: {ext}")
            return ""

    def chunk_text(self, text, chunk_size=1000, overlap=100):
        chunks = []
        for i in range(0, len(text), max(1, chunk_size - overlap)):
            chunks.append(text[i:i + chunk_size])
        return chunks

    def index_file(self, file_path, force=False):
        """
        Indexes a single file. Skips if the file modifications time hasn't changed,
        allowing the process to incrementally resume if it crashes.
        """
        if not os.path.exists(file_path):
            return f"Error: File {file_path} does not exist."
            
        file_mtime = os.path.getmtime(file_path)
        file_key = os.path.abspath(file_path)
        
        # Check if the file has already been indexed and hasn't changed
        if not force and file_key in self.index_state:
            last_mtime = self.index_state[file_key].get("mtime", 0)
            if file_mtime <= last_mtime:
                msg = f"Skipped {os.path.basename(file_path)} (already indexed with same mtime)."
                logging.info(msg)
                return msg

        text = self.extract_text_from_file(file_path)
        if not text.strip():
            msg = f"Failed to extract text from {os.path.basename(file_path)} or file is empty."
            logging.warning(msg)
            return msg
        
        chunks = self.chunk_text(text)
        if not chunks:
            return f"No valid chunks generated for {file_path}."

        ids = [f"{os.path.basename(file_path)}_{i}" for i in range(len(chunks))]
        metadatas = [{"source": file_path, "mtime": file_mtime} for _ in range(len(chunks))]

        try:
            self.collection.upsert(
                documents=chunks,
                metadatas=metadatas,
                ids=ids
            )
            
            # Update State
            self.index_state[file_key] = {
                "mtime": file_mtime,
                "timestamp": datetime.now().isoformat(),
                "chunks": len(chunks)
            }
            self._save_index_state()
            
            msg = f"Successfully indexed {len(chunks)} chunks from {os.path.basename(file_path)}."
            logging.info(msg)
            return msg
            
        except Exception as e:
            return f"Error indexing {file_path}: {e}"

    def index_directory(self, dir_path=None, force=False, force_recovery=False):
        """
        Walks a directory and indexes files incrementally.
        Defaults to the self-contained 'docs/' folder if dir_path is entirely omitted.
        
        Args:
            dir_path: Path to index. Defaults to docs/ folder
            force: Force re-index all files even if unchanged
            force_recovery: Auto-detect and fix index inconsistencies before indexing
        """
        # Auto-recovery: detect and fix inconsistencies
        if force_recovery:
            health = self.check_index_health()
            if health["chroma_count"] == 0 and health["state_chunks_recorded"] > 0:
                logging.warning("Recovery mode: Detected inconsistency, clearing state for clean reindex")
                self.index_state.clear()
                self._save_index_state()
                force = True  # Force reindex after clearing state
        
        if not dir_path:
            dir_path = DEFAULT_DOCS_DIR
            
        if not os.path.exists(dir_path):
            os.makedirs(dir_path, exist_ok=True)
            return f"Directory {dir_path} did not exist and was created. It is currently empty."

        results = []
        indexed_count = 0
        skipped_count = 0

        for root, _, files in os.walk(dir_path):
            for file in files:
                file_path = os.path.join(root, file)
                result = self.index_file(file_path, force=force)
                results.append(result)
                
                if "Skipped" in result:
                    skipped_count += 1
                elif "Successfully indexed" in result:
                    indexed_count += 1

        summary = f"\nDirectory Indexing Complete: {dir_path}\nTotal Files Processed: {len(files)}\nIndexed: {indexed_count} | Skipped (Cached): {skipped_count}"
        logging.info(summary)
        return "\n".join(results) + summary

    def search(self, query, n_results=5):
        try:
            results = self.collection.query(
                query_texts=[query],
                n_results=n_results
            )
            return results
        except Exception as e:
            logging.error(f"Error during search: {e}")
            return None
    def check_index_health(self):
        """
        Verifies if the index_state.json and ChromaDB are synchronized.
        Returns diagnostics and recommendations.
        """
        chroma_count = self.collection.count()
        state_total = sum(entry.get("chunks", 0) for entry in self.index_state.values())
        
        is_synchronized = (chroma_count > 0 and state_total > 0) or (chroma_count == 0 and state_total == 0)
        
        diagnosis = {
            "chroma_count": chroma_count,
            "state_chunks_recorded": state_total,
            "state_files_recorded": len(self.index_state),
            "synchronized": is_synchronized,
            "timestamp": datetime.now().isoformat()
        }
        
        if chroma_count == 0 and state_total > 0:
            diagnosis["warning"] = "INDEX INCONSISTENCY: index_state.json has records but ChromaDB is empty"
            diagnosis["recommendation"] = "Run: indexer.force_recovery() or indexer.index_directory(force_recovery=True)"
        elif chroma_count > 0 and state_total == 0:
            diagnosis["warning"] = "INDEX INCONSISTENCY: ChromaDB has data but index_state.json is empty"
            diagnosis["recommendation"] = "Run: indexer.reset_index() and reindex"
        elif not is_synchronized:
            diagnosis["warning"] = "INDEX POSSIBLY CORRUPTED"
            diagnosis["recommendation"] = "Run: indexer.reset_index() and full reindex"
        else:
            diagnosis["status"] = "HEALTHY"
        
        logging.info(f"Index Health: {diagnosis}")
        return diagnosis

    def force_recovery(self):
        """
        Auto-detects and fixes index inconsistencies.
        If index_state.json has records but ChromaDB is empty, forces reindexing.
        """
        health = self.check_index_health()
        
        if health["chroma_count"] == 0 and health["state_chunks_recorded"] > 0:
            logging.warning("Detected inconsistency: Forcing full reindex to recover...")
            self.index_state.clear()
            self._save_index_state()
            return self.index_directory(force=True)
        elif health["status"] == "HEALTHY":
            logging.info("Index is already healthy, no recovery needed")
            return "Index is healthy"
        else:
            logging.error("Index corruption detected, manual reset recommended")
            return "Index corruption detected. Run reset_index() for full rebuild."

    def reset_index(self):
        """
        Completely clears ChromaDB and index_state.json for a fresh start.
        Use this when you want to rebuild the entire index from scratch.
        """
        try:
            # Clear ChromaDB
            self.chroma_client.delete_collection(name="mcp_knowledge")
            # Reinitialize collection
            self.collection = self.chroma_client.get_or_create_collection(
                name="mcp_knowledge",
                embedding_function=self.embedding_function
            )
            logging.info("ChromaDB cleared")
        except Exception as e:
            logging.error(f"Error clearing ChromaDB: {e}")
        
        try:
            # Clear index state
            self.index_state.clear()
            self._save_index_state()
            logging.info("index_state.json cleared")
        except Exception as e:
            logging.error(f"Error clearing index state: {e}")
        
        return "Index reset complete. You can now rebuild with: indexer.index_directory()"