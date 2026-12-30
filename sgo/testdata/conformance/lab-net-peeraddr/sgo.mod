module example.com/lab-net-peeraddr

sgo 0.29.0
grant listen 127.0.0.1:47941
grant connect 127.0.0.1:47941
grant listen unix:peeraddr.sock
grant connect unix:peeraddr.sock
