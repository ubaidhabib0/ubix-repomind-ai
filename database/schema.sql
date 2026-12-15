CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS repo_analysis (repository text PRIMARY KEY, payload jsonb NOT NULL, fetched_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS source_chunks (repository text NOT NULL, commit_sha text NOT NULL, path text NOT NULL, chunk_index integer NOT NULL, content text NOT NULL, embedding_model text NOT NULL, embedding vector(384) NOT NULL, PRIMARY KEY(repository,commit_sha,path,chunk_index,embedding_model));
