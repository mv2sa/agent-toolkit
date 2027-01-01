import net from "node:net";

const server = net.createServer((client) => {
  const broker = net.createConnection("/broker/egress.sock");
  const close = () => {
    client.destroy();
    broker.destroy();
  };
  client.on("error", close);
  broker.on("error", close);
  client.pipe(broker);
  broker.pipe(client);
});

server.listen(18080, "127.0.0.1");
