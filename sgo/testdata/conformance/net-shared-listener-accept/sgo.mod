module example.com/net-shared-listener-accept

sgo 0.28.0
grant listen unix:shared.sock
grant connect unix:shared.sock
