import json
import asyncio
import unittest
import websockets
from websockets.server import serve

from src.cdp_client import AntigravityCDPClient, TargetConnection
from src.security import SecretRedactor
from src.risk_engine import RiskEngine


class TestMultiInstance(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.received_events = []
        self.client = AntigravityCDPClient(port=9333)

        async def handler(msg, details):
            self.received_events.append(details)

        self.client.register_approval_handler(handler)

    async def mock_cdp_server(self, websocket):
        """Simulate an active Antigravity IDE instance CDP debug socket."""
        try:
            async for message in websocket:
                data = json.loads(message)
                # Auto respond to Runtime.enable
                if data.get("method") == "Runtime.enable":
                    await websocket.send(json.dumps({"id": data.get("id"), "result": {}}))
        except websockets.ConnectionClosed:
            pass

    async def test_multi_instance_connection_handling(self):
        """Verify client attaches to multiple instances and receives actions from all of them."""
        server1 = await serve(self.mock_cdp_server, "127.0.0.1", 19333)
        server2 = await serve(self.mock_cdp_server, "127.0.0.1", 19334)

        conn1 = TargetConnection(
            ws_url="ws://127.0.0.1:19333",
            title="Antigravity Workspace A",
            port=19333,
            target_url="http://localhost:19333"
        )
        conn2 = TargetConnection(
            ws_url="ws://127.0.0.1:19334",
            title="Antigravity Workspace B",
            port=19334,
            target_url="http://localhost:19334"
        )

        self.client.connections[conn1.ws_url] = conn1
        self.client.connections[conn2.ws_url] = conn2

        worker1 = asyncio.create_task(self.client._target_listener_worker(conn1))
        worker2 = asyncio.create_task(self.client._target_listener_worker(conn2))

        for _ in range(40):
            if conn1.connected and conn2.connected:
                break
            await asyncio.sleep(0.05)

        self.assertTrue(conn1.connected)
        self.assertTrue(conn2.connected)
        self.assertTrue(self.client.connected)

        # Simulate approval event from Instance 1 (Workspace A)
        msg1 = {
            "id": 1,
            "method": "Antigravity.run_command",
            "params": {"command": "pytest tests/", "cwd": "/WorkspaceA"}
        }
        await self.client._process_raw_message(json.dumps(msg1), conn1)

        # Simulate approval event from Instance 2 (Workspace B)
        msg2 = {
            "id": 2,
            "method": "Antigravity.run_command",
            "params": {"command": "npm run dev", "cwd": "/WorkspaceB"}
        }
        await self.client._process_raw_message(json.dumps(msg2), conn2)

        self.assertEqual(len(self.received_events), 2)
        self.assertEqual(self.received_events[0]["instance_title"], "Antigravity Workspace A")
        self.assertEqual(self.received_events[0]["instance_port"], 19333)
        self.assertEqual(self.received_events[1]["instance_title"], "Antigravity Workspace B")
        self.assertEqual(self.received_events[1]["instance_port"], 19334)

        # Clean up
        worker1.cancel()
        worker2.cancel()
        server1.close()
        server2.close()
        await server1.wait_closed()
        await server2.wait_closed()


if __name__ == "__main__":
    unittest.main()
