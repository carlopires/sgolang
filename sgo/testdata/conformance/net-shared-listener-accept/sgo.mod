module example.com/net-shared-listener-accept

sgo 0.38.0
grant listen unix:shared.sock
grant connect unix:shared.sock
