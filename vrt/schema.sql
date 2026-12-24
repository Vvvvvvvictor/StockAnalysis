CREATE TABLE IF NOT EXISTS companies(symbol TEXT PRIMARY KEY, company TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS watchlists(symbol TEXT PRIMARY KEY REFERENCES companies);
CREATE TABLE IF NOT EXISTS records(symbol TEXT, dataset TEXT, period TEXT, published TEXT, retrieved TEXT, provider TEXT, revision TEXT, payload TEXT, PRIMARY KEY(symbol,dataset,period,retrieved));
CREATE TABLE IF NOT EXISTS attempts(symbol TEXT,dataset TEXT,at TEXT,provider TEXT,status TEXT,error TEXT,ms INTEGER,success_at TEXT,PRIMARY KEY(symbol,dataset,at));
CREATE TABLE IF NOT EXISTS valuation_results(symbol TEXT,at TEXT,id TEXT PRIMARY KEY,snapshot TEXT);
CREATE INDEX IF NOT EXISTS history ON valuation_results(symbol,at);
CREATE TABLE IF NOT EXISTS pipeline_runs(id TEXT PRIMARY KEY,summary TEXT);
CREATE VIEW IF NOT EXISTS valuation_parameters AS SELECT id,json_extract(snapshot,'$.valuation_parameters') AS parameters FROM valuation_results;
CREATE VIEW IF NOT EXISTS data_quality AS SELECT * FROM attempts;
