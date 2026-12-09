"""MCP server: real stdio transport, three read-only tools, one resource."""
from fastmcp import FastMCP
from catalog import get_restaurant_info, recommend_by_vibe, get_review, get_culinary_map

mcp = FastMCP('Connoisseur-Server')
mcp.tool()(get_restaurant_info)
mcp.tool()(recommend_by_vibe)
mcp.tool()(get_review)
mcp.resource('culinary-map://california')(get_culinary_map)

if __name__ == '__main__':
    mcp.run()
