#!/usr/bin/env bash
# =============================================================================
# StockFlow — One-Shot Setup & Run Script
# =============================================================================
# Usage:
#   chmod +x run_all.sh
#   ./run_all.sh
#
# What it does:
#   1. Creates a Python virtual environment
#   2. Installs all dependencies
#   3. Runs the full test suite (Part 1 + Part 3 verified)
#   4. Creates + migrates the SQLite database
#   5. Seeds demo data
#   6. Starts the Flask development server on http://127.0.0.1:5000
# =============================================================================

set -e  # Exit on first error

GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m' # No Color

echo -e "${CYAN}========================================${NC}"
echo -e "${CYAN}   StockFlow — B2B Inventory Platform   ${NC}"
echo -e "${CYAN}========================================${NC}"

# ── Step 1: Virtual environment ──────────────────────────────────────────────
if [ ! -d "venv" ]; then
    echo -e "\n${YELLOW}[1/5] Creating virtual environment...${NC}"
    python3 -m venv venv
fi
source venv/bin/activate
echo -e "${GREEN}✓ Virtual environment ready${NC}"

# ── Step 2: Install dependencies ─────────────────────────────────────────────
echo -e "\n${YELLOW}[2/5] Installing dependencies...${NC}"
pip install -q -r requirements.txt
echo -e "${GREEN}✓ Dependencies installed${NC}"

# ── Step 3: Run tests ─────────────────────────────────────────────────────────
echo -e "\n${YELLOW}[3/5] Running test suite...${NC}"
python -m pytest tests/ -v --tb=short
echo -e "${GREEN}✓ All tests passed${NC}"

# ── Step 4: Set up the database ───────────────────────────────────────────────
echo -e "\n${YELLOW}[4/5] Setting up database...${NC}"
export FLASK_APP=run.py
# Remove stale DB and migrations for a clean run
rm -f instance/stockflow.db
rm -rf migrations/

flask db init
flask db migrate -m "initial schema"
flask db upgrade
echo -e "${GREEN}✓ Database ready${NC}"

# ── Step 5: Seed demo data & start server ─────────────────────────────────────
echo -e "\n${YELLOW}[5/5] Seeding demo data and starting server...${NC}"
echo ""
echo -e "${CYAN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
echo -e "${CYAN}  Demo endpoints to try in another terminal:${NC}"
echo ""
echo -e "  ${GREEN}# Health check${NC}"
echo -e "  curl http://127.0.0.1:5000/api/health"
echo ""
echo -e "  ${GREEN}# Seed demo data (run once)${NC}"
echo -e "  curl -X POST http://127.0.0.1:5000/api/seed"
echo ""
echo -e "  ${GREEN}# Low-stock alerts for company 1${NC}"
echo -e "  curl http://127.0.0.1:5000/api/companies/1/alerts/low-stock | python3 -m json.tool"
echo ""
echo -e "  ${GREEN}# Create a product (Part 1 fix demo)${NC}"
echo -e "  curl -X POST http://127.0.0.1:5000/api/products \\"
echo -e "    -H 'Content-Type: application/json' \\"
echo -e "    -d '{\"name\":\"Test Widget\",\"sku\":\"TWT-001\",\"price\":19.99,\"warehouse_id\":1,\"initial_quantity\":50}'"
echo -e "${CYAN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
echo ""
echo -e "  ${YELLOW}Server starting on http://127.0.0.1:5000${NC}"
echo -e "  ${YELLOW}Press Ctrl+C to stop${NC}"
echo ""

python run.py
