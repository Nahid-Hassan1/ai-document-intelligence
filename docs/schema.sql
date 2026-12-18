-- PostgreSQL schema (generated with pg_dump --schema-only from the SQLAlchemy models in backend/app/db/models.py).
-- The application creates it automatically on startup; this file is for reference.
CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;
COMMENT ON EXTENSION vector IS 'vector data type and ivfflat and hnsw access methods';
CREATE TABLE public.corrections (
    id bigint NOT NULL,
    invoice_id uuid NOT NULL,
    field character varying(50) NOT NULL,
    old_value text,
    new_value text,
    corrected_by character varying(100),
    reason text,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);
CREATE SEQUENCE public.corrections_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.corrections_id_seq OWNED BY public.corrections.id;
CREATE TABLE public.document_pages (
    id bigint NOT NULL,
    document_id uuid NOT NULL,
    page_index integer NOT NULL,
    label character varying(120) NOT NULL,
    method character varying(20) NOT NULL,
    text text NOT NULL,
    ocr_confidence double precision,
    rows jsonb,
    text_tsv tsvector GENERATED ALWAYS AS (to_tsvector('simple'::regconfig, COALESCE(text, ''::text))) STORED NOT NULL
);
CREATE SEQUENCE public.document_pages_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.document_pages_id_seq OWNED BY public.document_pages.id;
CREATE TABLE public.documents (
    id uuid NOT NULL,
    batch_id uuid,
    filename character varying(255) NOT NULL,
    file_type character varying(10),
    size_bytes bigint NOT NULL,
    sha256 character varying(64) NOT NULL,
    storage_path character varying(500) NOT NULL,
    document_kind character varying(10) DEFAULT 'invoice'::character varying NOT NULL,
    status character varying(20) NOT NULL,
    stage character varying(30),
    progress integer NOT NULL,
    error_stage character varying(30),
    error_code character varying(50),
    error_message text,
    attempts integer NOT NULL,
    page_count integer,
    used_ocr boolean,
    ocr_confidence double precision,
    warnings jsonb NOT NULL,
    timings_ms jsonb NOT NULL,
    llm_provider character varying(30),
    llm_model character varying(80),
    prompt_version character varying(40),
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);
CREATE TABLE public.invoices (
    id uuid NOT NULL,
    document_id uuid NOT NULL,
    "position" integer NOT NULL,
    invoice_number character varying(100),
    invoice_date date,
    supplier_name character varying(255),
    customer_name character varying(255),
    subtotal numeric(16,2),
    tax numeric(16,2),
    total numeric(16,2),
    currency character varying(3),
    confidence jsonb NOT NULL,
    evidence jsonb NOT NULL,
    extraction_warnings jsonb NOT NULL,
    raw_extraction jsonb NOT NULL,
    pages integer[] NOT NULL,
    validation_status character varying(20) NOT NULL,
    reviewed boolean NOT NULL,
    reviewed_at timestamp with time zone,
    embedding public.vector(768),
    search_tsv tsvector GENERATED ALWAYS AS (to_tsvector('simple'::regconfig, (((((((COALESCE(invoice_number, ''::character varying))::text || ' '::text) || (COALESCE(supplier_name, ''::character varying))::text) || ' '::text) || (COALESCE(customer_name, ''::character varying))::text) || ' '::text) || (COALESCE(currency, ''::character varying))::text))) STORED NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);
CREATE TABLE public.line_items (
    id bigint NOT NULL,
    invoice_id uuid NOT NULL,
    "position" integer NOT NULL,
    description text,
    quantity numeric(16,4),
    unit_price numeric(16,4),
    amount numeric(16,2),
    confidence double precision NOT NULL
);
CREATE SEQUENCE public.line_items_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.line_items_id_seq OWNED BY public.line_items.id;
CREATE TABLE public.processing_events (
    id bigint NOT NULL,
    document_id uuid NOT NULL,
    event character varying(40) NOT NULL,
    detail jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);
CREATE SEQUENCE public.processing_events_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.processing_events_id_seq OWNED BY public.processing_events.id;
CREATE TABLE public.validation_issues (
    id bigint NOT NULL,
    invoice_id uuid NOT NULL,
    code character varying(50) NOT NULL,
    severity character varying(10) NOT NULL,
    field character varying(50),
    message text NOT NULL
);
CREATE SEQUENCE public.validation_issues_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE public.validation_issues_id_seq OWNED BY public.validation_issues.id;
ALTER TABLE ONLY public.corrections ALTER COLUMN id SET DEFAULT nextval('public.corrections_id_seq'::regclass);
ALTER TABLE ONLY public.document_pages ALTER COLUMN id SET DEFAULT nextval('public.document_pages_id_seq'::regclass);
ALTER TABLE ONLY public.line_items ALTER COLUMN id SET DEFAULT nextval('public.line_items_id_seq'::regclass);
ALTER TABLE ONLY public.processing_events ALTER COLUMN id SET DEFAULT nextval('public.processing_events_id_seq'::regclass);
ALTER TABLE ONLY public.validation_issues ALTER COLUMN id SET DEFAULT nextval('public.validation_issues_id_seq'::regclass);
ALTER TABLE ONLY public.corrections
    ADD CONSTRAINT corrections_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.document_pages
    ADD CONSTRAINT document_pages_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.documents
    ADD CONSTRAINT documents_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.invoices
    ADD CONSTRAINT invoices_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.line_items
    ADD CONSTRAINT line_items_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.processing_events
    ADD CONSTRAINT processing_events_pkey PRIMARY KEY (id);
ALTER TABLE ONLY public.validation_issues
    ADD CONSTRAINT validation_issues_pkey PRIMARY KEY (id);
CREATE INDEX ix_corrections_invoice_id ON public.corrections USING btree (invoice_id);
CREATE INDEX ix_document_pages_document_id ON public.document_pages USING btree (document_id);
CREATE INDEX ix_documents_batch_id ON public.documents USING btree (batch_id);
CREATE INDEX ix_documents_created_at ON public.documents USING btree (created_at);
CREATE INDEX ix_documents_sha256 ON public.documents USING btree (sha256);
CREATE INDEX ix_documents_status ON public.documents USING btree (status);
CREATE INDEX ix_invoices_currency ON public.invoices USING btree (currency);
CREATE INDEX ix_invoices_document_id ON public.invoices USING btree (document_id);
CREATE INDEX ix_invoices_embedding ON public.invoices USING hnsw (embedding public.vector_cosine_ops);
CREATE INDEX ix_invoices_invoice_date ON public.invoices USING btree (invoice_date);
CREATE INDEX ix_invoices_invoice_number ON public.invoices USING btree (invoice_number);
CREATE INDEX ix_invoices_search_tsv ON public.invoices USING gin (search_tsv);
CREATE INDEX ix_invoices_supplier_name ON public.invoices USING btree (supplier_name);
CREATE INDEX ix_invoices_total ON public.invoices USING btree (total);
CREATE INDEX ix_invoices_validation_status ON public.invoices USING btree (validation_status);
CREATE INDEX ix_line_items_invoice_id ON public.line_items USING btree (invoice_id);
CREATE INDEX ix_pages_text_tsv ON public.document_pages USING gin (text_tsv);
CREATE INDEX ix_processing_events_document_id ON public.processing_events USING btree (document_id);
CREATE INDEX ix_validation_issues_code ON public.validation_issues USING btree (code);
CREATE INDEX ix_validation_issues_invoice_id ON public.validation_issues USING btree (invoice_id);
ALTER TABLE ONLY public.corrections
    ADD CONSTRAINT corrections_invoice_id_fkey FOREIGN KEY (invoice_id) REFERENCES public.invoices(id) ON DELETE CASCADE;
ALTER TABLE ONLY public.document_pages
    ADD CONSTRAINT document_pages_document_id_fkey FOREIGN KEY (document_id) REFERENCES public.documents(id) ON DELETE CASCADE;
ALTER TABLE ONLY public.invoices
    ADD CONSTRAINT invoices_document_id_fkey FOREIGN KEY (document_id) REFERENCES public.documents(id) ON DELETE CASCADE;
ALTER TABLE ONLY public.line_items
    ADD CONSTRAINT line_items_invoice_id_fkey FOREIGN KEY (invoice_id) REFERENCES public.invoices(id) ON DELETE CASCADE;
ALTER TABLE ONLY public.processing_events
    ADD CONSTRAINT processing_events_document_id_fkey FOREIGN KEY (document_id) REFERENCES public.documents(id) ON DELETE CASCADE;
ALTER TABLE ONLY public.validation_issues
    ADD CONSTRAINT validation_issues_invoice_id_fkey FOREIGN KEY (invoice_id) REFERENCES public.invoices(id) ON DELETE CASCADE;
