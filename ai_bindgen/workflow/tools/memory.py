# LangChain tools for file reading, vector DB storage, and retrieval

from langchain.embeddings.base import Embeddings
from langchain_community.vectorstores import FAISS
from langchain_community.embeddings import GPT4AllEmbeddings
from langchain_community.docstore.document import Document

class LongTermMemory:
    """Reusable tool for storing and retrieving code/document chunks in a vector database."""
    def __init__(self, embeddings: Embeddings | None = None):
        if embeddings is None:
            model_name = "all-MiniLM-L6-v2.gguf2.f16.gguf"
            gpt4all_kwargs = {'allow_download': 'True'}
            embeddings = GPT4AllEmbeddings(  # pyright: ignore[reportCallIssue] (client is auto-set later during validation!)
                model_name=model_name,
                gpt4all_kwargs=gpt4all_kwargs
            )
        self.embeddings: Embeddings = embeddings
        self.vectorstore: FAISS = FAISS.from_documents([Document("-")], self.embeddings)

    def load(self, dir: str) -> None:
        """Load the vectorstore from disk."""
        self.vectorstore = FAISS.load_local(dir, self.embeddings, allow_dangerous_deserialization = True)

    def save(self, dir: str) -> None:
        """Persist the vectorstore to disk."""
        self.vectorstore.save_local(dir)

    def add_documents(self, docs: list[Document]) -> None:
        """Add documents (list of langchain Document) to the vectorstore."""
        self.vectorstore.add_documents(docs)  # pyright: ignore[reportUnusedCallResult]

    def search(self, query: str, k: int = 3) -> list[Document]:
        """Search for relevant chunks in the vectorstore."""
        return self.vectorstore.similarity_search(query, k)  # pyright: ignore[reportUnknownMemberType]
