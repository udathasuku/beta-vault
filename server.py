import json
import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from quant_engine.core import init_sqlite_db
from quant_engine.services.mcp_portfolio_governance import mcp_json_rpc_gateway

app = FastAPI(title="BetaVault API Gateway")

# Allow CORS for local Angular development
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.on_event("startup")
def startup_event():
    # Initialize schema and seed mock data
    init_sqlite_db()

@app.post("/api/rpc")
async def rpc_endpoint(request: Request):
    """
    HTTP POST RPC endpoint routing JSON-RPC calls 
    from the Angular frontend directly into the MCP Gateway.
    """
    body_bytes = await request.body()
    body_str = body_bytes.decode("utf-8")
    
    # Delegate to core JSON-RPC handler
    response_str = mcp_json_rpc_gateway(body_str)
    
    # Parse back to dictionary so FastAPI returns a proper JSON content-type
    return json.loads(response_str)

if __name__ == "__main__":
    # Start the server on port 8000
    uvicorn.run(app, host="127.0.0.1", port=8000)
