import asyncio
import os
import json
import logging
from typing import Optional, Dict, Any
from mcp.server import Server, NotificationOptions
from mcp.server.models import InitializationOptions
import mcp.server.stdio
from mcp.types import Tool, TextContent
from rag_indexer import RAGIndexer

try:
    from notebooklm import NotebookLMClient
except ImportError:
    NotebookLMClient = None

# Load Configuration
from dotenv import load_dotenv
load_dotenv()

# Initialize Server and Indexers
server = Server("mcp_rag")

db_paths_str = os.getenv("RAG_DB_PATHS", "")
if db_paths_str:
    DB_PATHS = [p.strip() for p in db_paths_str.split(",")]
else:
    DB_PATHS = [os.path.join(os.path.dirname(__file__), "db")]

indexers = [RAGIndexer(db_path=path) for path in DB_PATHS]
primary_indexer = indexers[0] if indexers else None
notebooklm_client = None


async def init_notebooklm():
    """Initialize NotebookLM client from stored credentials"""
    global notebooklm_client
    if NotebookLMClient is None:
        return False
    
    try:
        notebooklm_client = await NotebookLMClient.from_storage()
        logger.info("NotebookLM client initialized successfully")
        return True
    except Exception as e:
        logger.error(f"Failed to initialize NotebookLM: {e}")
        return False


async def notebooklm_create_notebook(name: str) -> Dict[str, Any]:
    """Create a new notebook"""
    if not notebooklm_client:
        return {"success": False, "error": "NotebookLM not initialized"}
    
    try:
        notebook = await notebooklm_client.notebooks.create(name)
        logger.info(f"Created notebook: {name}")
        return {
            "success": True,
            "notebook_id": notebook.id,
            "name": notebook.title
        }
    except Exception as e:
        logger.error(f"Error creating notebook: {e}")
        return {"success": False, "error": str(e)}


async def notebooklm_add_source(notebook_id: str, source_path: str) -> Dict[str, Any]:
    """Add source (URL or file) to notebook"""
    if not notebooklm_client:
        return {"success": False, "error": "NotebookLM not initialized"}
    
    try:
        if source_path.startswith(("http://", "https://")):
            source = await notebooklm_client.sources.add_url(notebook_id, source_path, wait=True)
        else:
            if not os.path.exists(source_path):
                raise FileNotFoundError(f"File not found: {source_path}")
            source = await notebooklm_client.sources.add_file(notebook_id, source_path, wait=True)
        
        logger.info(f"Added source: {source_path}")
        return {
            "success": True,
            "source_id": source.id,
            "title": source.title
        }
    except Exception as e:
        logger.error(f"Error adding source: {e}")
        return {"success": False, "error": str(e)}


async def notebooklm_chat(notebook_id: str, question: str) -> Dict[str, Any]:
    """Ask a question to the notebook"""
    if not notebooklm_client:
        return {"success": False, "error": "NotebookLM not initialized"}
    
    try:
        result = await notebooklm_client.chat.ask(notebook_id, question)
        logger.info(f"Chat response received")
        return {
            "success": True,
            "question": question,
            "answer": result.answer
        }
    except Exception as e:
        logger.error(f"Error in chat: {e}")
        return {"success": False, "error": str(e)}


async def notebooklm_generate_content(
    notebook_id: str,
    content_type: str,
    instructions: str = ""
) -> Dict[str, Any]:
    """Generate content from notebook"""
    if not notebooklm_client:
        return {"success": False, "error": "NotebookLM not initialized"}
    
    try:
        if content_type == "audio":
            status = await notebooklm_client.artifacts.generate_audio(
                notebook_id,
                instructions=instructions
            )
        elif content_type == "video":
            status = await notebooklm_client.artifacts.generate_video(notebook_id)
        elif content_type == "quiz":
            status = await notebooklm_client.artifacts.generate_quiz(notebook_id)
        elif content_type == "flashcards":
            status = await notebooklm_client.artifacts.generate_flashcards(notebook_id)
        elif content_type == "slide_deck":
            status = await notebooklm_client.artifacts.generate_slide_deck(notebook_id)
        else:
            return {"success": False, "error": f"Unknown content type: {content_type}"}
        
        await notebooklm_client.artifacts.wait_for_completion(notebook_id, status.task_id)
        logger.info(f"Generated {content_type}")
        
        return {
            "success": True,
            "task_id": status.task_id,
            "content_type": content_type,
            "status": "completed"
        }
    except Exception as e:
        logger.error(f"Error generating content: {e}")
        return {"success": False, "error": str(e)}


async def notebooklm_download_artifact(
    notebook_id: str,
    artifact_type: str,
    output_path: str
) -> Dict[str, Any]:
    """Download generated artifact"""
    if not notebooklm_client:
        return {"success": False, "error": "NotebookLM not initialized"}
    
    try:
        os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
        
        if artifact_type == "audio":
            await notebooklm_client.artifacts.download_audio(notebook_id, output_path)
        elif artifact_type == "video":
            await notebooklm_client.artifacts.download_video(notebook_id, output_path)
        elif artifact_type == "quiz":
            await notebooklm_client.artifacts.download_quiz(notebook_id, output_path, output_format="json")
        elif artifact_type == "flashcards":
            await notebooklm_client.artifacts.download_flashcards(notebook_id, output_path, output_format="json")
        elif artifact_type == "slide-deck":
            await notebooklm_client.artifacts.download_slide_deck(notebook_id, output_path)
        else:
            return {"success": False, "error": f"Unknown artifact type: {artifact_type}"}
        
        file_size = os.path.getsize(output_path) if os.path.exists(output_path) else 0
        logger.info(f"Downloaded {artifact_type} to {output_path}")
        
        return {
            "success": True,
            "artifact_type": artifact_type,
            "output_path": output_path,
            "file_size": file_size
        }
    except Exception as e:
        logger.error(f"Error downloading artifact: {e}")
        return {"success": False, "error": str(e)}


async def notebooklm_list_notebooks() -> Dict[str, Any]:
    """List all notebooks"""
    if not notebooklm_client:
        return {"success": False, "error": "NotebookLM not initialized"}
    
    try:
        notebooks = await notebooklm_client.notebooks.list()
        logger.info(f"Retrieved {len(notebooks)} notebooks")
        return {
            "success": True,
            "count": len(notebooks),
            "notebooks": [
                {"id": nb.id, "name": nb.title}
                for nb in notebooks
            ]
        }
    except Exception as e:
        logger.error(f"Error listing notebooks: {e}")
        return {"success": False, "error": str(e)}

@server.list_tools()
async def list_tools() -> list[Tool]:
    """List available MCP tools from this server."""
    return [
        Tool(
            name="search_engine_knowledge",
            description="Queries the local ChromaDB for architecture rules, C++, Vulkan, SDL3, OpenGL, Jolt Physics, or DOD patterns.",
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "The search query (e.g., 'How is memory alignment handled?')"
                    },
                    "domain": {
                        "type": "string",
                        "description": "The specific domain to search within (e.g., 'Vulkan', 'DOD', 'C++')"
                    }
                },
                "required": ["query", "domain"]
            }
        ),
        Tool(
            name="index_knowledge_file",
            description="Ingests new files (PDF, Image, .cpp, .h, or .md) into the local ChromaDB. If no path is provided, it automatically indexes all files in the tools/mcp_rag/docs directory, resuming only those that have changed.",
            inputSchema={
                "type": "object",
                "properties": {
                    "file_path": {
                        "type": "string",
                        "description": "Optional: Absolute path to the file or directory to index. If omitted, defaults to tools/mcp_rag/docs."
                    },
                    "force_reindex": {
                        "type": "boolean",
                        "description": "Optional: If True, forces the file to be re-indexed even if it hasn't been modified."
                    }
                },
                "required": []
            }
        ),
        Tool(
            name="notebooklm_create_notebook",
            description="Create a new notebook in Google NotebookLM for content research and generation.",
            inputSchema={
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "Name of the notebook to create"
                    }
                },
                "required": ["name"]
            }
        ),
        Tool(
            name="notebooklm_add_source",
            description="Add a source to a NotebookLM notebook (supports URLs, PDFs, text files, etc)",
            inputSchema={
                "type": "object",
                "properties": {
                    "notebook_id": {
                        "type": "string",
                        "description": "ID of the notebook (from create_notebook)"
                    },
                    "source_path": {
                        "type": "string",
                        "description": "URL or file path to add as source"
                    }
                },
                "required": ["notebook_id", "source_path"]
            }
        ),
        Tool(
            name="notebooklm_chat",
            description="Ask a question to a NotebookLM notebook",
            inputSchema={
                "type": "object",
                "properties": {
                    "notebook_id": {
                        "type": "string",
                        "description": "ID of the notebook"
                    },
                    "question": {
                        "type": "string",
                        "description": "Question to ask about notebook contents"
                    }
                },
                "required": ["notebook_id", "question"]
            }
        ),
        Tool(
            name="notebooklm_generate_content",
            description="Generate content from NotebookLM (audio, video, quiz, flashcards, slides)",
            inputSchema={
                "type": "object",
                "properties": {
                    "notebook_id": {
                        "type": "string",
                        "description": "ID of the notebook"
                    },
                    "content_type": {
                        "type": "string",
                        "enum": ["audio", "video", "quiz", "flashcards", "slide_deck"],
                        "description": "Type of content to generate"
                    },
                    "instructions": {
                        "type": "string",
                        "description": "Optional instructions for content generation"
                    }
                },
                "required": ["notebook_id", "content_type"]
            }
        ),
        Tool(
            name="notebooklm_download_artifact",
            description="Download generated content from NotebookLM",
            inputSchema={
                "type": "object",
                "properties": {
                    "notebook_id": {
                        "type": "string",
                        "description": "ID of the notebook"
                    },
                    "artifact_type": {
                        "type": "string",
                        "enum": ["audio", "video", "quiz", "flashcards", "slide-deck"],
                        "description": "Type of artifact to download"
                    },
                    "output_path": {
                        "type": "string",
                        "description": "Local path where to save the artifact"
                    }
                },
                "required": ["notebook_id", "artifact_type", "output_path"]
            }
        ),
        Tool(
            name="notebooklm_list_notebooks",
            description="List all NotebookLM notebooks",
            inputSchema={
                "type": "object",
                "properties": {}
            }
        )
    ]

@server.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    """Handle tool execution requests."""
    if name == "search_engine_knowledge":
        query = arguments.get("query", "")
        domain = arguments.get("domain", "")
        full_query = f"{domain} {query}".strip()
        
        all_docs = []
        all_metadatas = []
        
        # Search across all indexers
        for idx in indexers:
            results = idx.search(full_query, n_results=3) # Get top 3 from each
            if results and results.get('documents') and len(results['documents']) > 0 and results['documents'][0]:
                all_docs.extend(results['documents'][0])
                all_metadatas.extend(results['metadatas'][0])
        
        if all_docs:
            response_text = f"Search Results (from {len(indexers)} databases):\n\n"
            # Sort or just limit to top 5-7 total
            for i, doc in enumerate(all_docs[:7]):
                source = all_metadatas[i].get("source", "Unknown Source")
                response_text += f"--- Source: {source} ---\n{doc}\n\n"
            return [TextContent(type="text", text=response_text)]
        else:
            return [TextContent(type="text", text="No relevant information found in any database.")]
            
    elif name == "index_knowledge_file":
        file_path = arguments.get("file_path", "")
        force = arguments.get("force_reindex", False)
        
        if not primary_indexer:
            return [TextContent(type="text", text="Error: No indexer available for indexing.")]

        # If omitted or directory, run directory indexing
        if not file_path or os.path.isdir(file_path):
            result = primary_indexer.index_directory(dir_path=file_path, force=force)
        else:
            result = primary_indexer.index_file(file_path, force=force)
            
        return [TextContent(type="text", text=result)]
    
    elif name.startswith("notebooklm_"):
        # Initialize NotebookLM if not already done
        if not notebooklm_client:
            await init_notebooklm()
        
        if name == "notebooklm_create_notebook":
            result = await notebooklm_create_notebook(arguments.get("name"))
        elif name == "notebooklm_add_source":
            result = await notebooklm_add_source(
                arguments.get("notebook_id"),
                arguments.get("source_path")
            )
        elif name == "notebooklm_chat":
            result = await notebooklm_chat(
                arguments.get("notebook_id"),
                arguments.get("question")
            )
        elif name == "notebooklm_generate_content":
            result = await notebooklm_generate_content(
                arguments.get("notebook_id"),
                arguments.get("content_type"),
                arguments.get("instructions", "")
            )
        elif name == "notebooklm_download_artifact":
            result = await notebooklm_download_artifact(
                arguments.get("notebook_id"),
                arguments.get("artifact_type"),
                arguments.get("output_path")
            )
        elif name == "notebooklm_list_notebooks":
            result = await notebooklm_list_notebooks()
        else:
            result = {"success": False, "error": f"Unknown NotebookLM tool: {name}"}
        
        return [TextContent(type="text", text=json.dumps(result, indent=2))]
        
    else:
        raise ValueError(f"Unknown tool: {name}")

async def main():
    """Starts the standard input/output MCP server."""
    async with mcp.server.stdio.stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            InitializationOptions(
                server_name="mcp_rag",
                server_version="1.0.0",
                capabilities=server.get_capabilities(
                    notification_options=NotificationOptions(),
                    experimental_capabilities={}
                )
            )
        )

if __name__ == "__main__":
    asyncio.run(main())
