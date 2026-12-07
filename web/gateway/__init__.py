"""Browser gateway of the Discord Remote Client.

Serves the web client and tunnels the Guacamole protocol between the browser
(WebSocket) and guacd (TCP), which in turn connects to the local xrdp server.
"""

__version__ = "1.0.0"
