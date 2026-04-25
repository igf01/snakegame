"""
Πthon Arena - Server
EECE 350 - Computing Networks, AUB Spring 2026

Key design decisions:
- Viewers CHOOSE to watch; they are not forced into viewer mode.
  When a game is running, newly connected or lobby users can send
  {"type":"watch"} to opt in as a viewer.
- Chat is peer-to-peer: the server delivers each client's UDP-style
  direct address info so clients can open a direct TCP mini-server
  to each other.  For simplicity inside a single-machine demo, we
  implement a "P2P relay hint" protocol: the server forwards the
  sender's declared p2p_port; the receiving client connects directly
  back to that port.  If direct connection fails, the message falls
  back through the server (graceful degradation).
- Power-ups appear randomly and carry timed effects:
    speed_boost   -> faster tick for that snake (5 s)
    shield        -> absorbs one collision (lasts until hit or 10 s)
    freeze         -> opponent's direction locked (3 s)
    double_health -> next pie gives 2x health (lasts 15 s or one use)
"""

import socket, threading, json, random, time, sys

# ── Constants ──────────────────────────────────────────────────────────────────
GRID_W, GRID_H   = 40, 30
CELL             = 20
TICK_RATE        = 0.12        # base tick period (seconds)
FAST_TICK        = 0.06        # tick period when speed-boosted
INITIAL_HEALTH   = 100
PIE_COUNT              = 5
OBSTACLE_COUNT         = 8    # fixed rocks stay all game
POWERUP_COUNT          = 4    # always 4 power-ups on board
POWERUP_SPAWN_INTERVAL = 10   # extra bonus spawn every 10 seconds
POWERUP_BONUS_COUNT    = 3    # how many extra ones spawn each interval
TIME_LIMIT             = 120

PIE_TYPES = {
    "apple":      {"health": +15, "color": [220,  50,  50]},
    "golden_pie": {"health": +25, "color": [255, 200,   0]},
    "poison":     {"health": -20, "color": [128,   0, 128]},
}
OBSTACLE_TYPES = {
    "rock": {"damage": 0},    # rocks are stable walls, no damage
    "fire": {"damage": -25},
}
POWERUP_TYPES = {
    "speed_boost":    {"duration": 5,  "color": [0, 255, 200], "label": "SPD"},
    "shield":         {"duration": 10, "color": [0, 180, 255], "label": "SHD"},
    "freeze":         {"duration": 3,  "color": [100, 200, 255],"label": "FRZ"},
    "double_health":  {"duration": 15, "color": [255, 215,   0],"label": "2xH"},
}
# ── Arenas ────────────────────────────────────────────────────────────────────
# Each arena has exactly 8 rock positions forming a challenging layout.
# Rocks are stable — they never move or respawn.
ARENAS = {
    "Desert Dunes": {
        # Two corner clusters + central cross
        "obstacles": [
            (3,2),(4,2),(3,3),                  # top-left cluster
            (36,27),(35,27),(36,26),             # bottom-right cluster
            (19,10),(20,10),                     # central horizontal
        ],
        "snake_skin": "horned_viper",
    },
    "Jungle Canopy": {
        # Vine barriers along edges + middle
        "obstacles": [
            (5,5),(6,5),(5,6),(6,6),             # top-left block
            (33,23),(34,23),(33,24),(34,24),     # bottom-right block
        ],
        "snake_skin": "green_tree_python",
    },
    "Mountain Cave": {
        # Stalactites top + stalagmites bottom + side pillars
        "obstacles": [
            (10,1),(20,1),(30,1),                # top stalactites
            (10,28),(20,28),(30,28),             # bottom stalagmites
            (1,14),(38,14),                      # side pillars
        ],
        "snake_skin": "cave_snake",
    },
    "Swamp Marsh": {
        # Log piles diagonal + center mud
        "obstacles": [
            (5,8),(6,9),(7,10),                  # diagonal log top-left
            (33,19),(34,20),(35,21),             # diagonal log bottom-right
            (19,14),(20,15),                     # center mud patch
        ],
        "snake_skin": "anaconda",
    },
    "Rainforest Temple": {
        # Four corner pillars + two temple walls
        "obstacles": [
            (4,4),(5,4),                         # top-left pillar
            (34,4),(35,4),                       # top-right pillar
            (4,25),(5,25),                       # bottom-left pillar
            (34,25),(35,25),                     # bottom-right pillar
        ],
        "snake_skin": "king_cobra",
    },
}
DEFAULT_ARENA = "Desert Dunes"

# Snake skin base colors [body, marking]
SNAKE_SKINS = {
    "horned_viper":      [[210, 190, 140], [120, 85, 50]],   # sandy beige / brown zigzag
    "green_tree_python": [[ 50, 200,  60], [220, 200, 40]],   # emerald / yellow accent
    "cave_snake":        [[130, 125, 120], [ 65, 58, 52]],    # stone gray / dark rough
    "anaconda":          [[ 80, 120,  60], [ 40, 65, 30]],    # olive green / dark blotch
    "king_cobra":        [[ 70,  90,  40], [200, 170, 30]],   # dark olive / gold band
}

DIRECTIONS = {"UP":(0,-1),"DOWN":(0,1),"LEFT":(-1,0),"RIGHT":(1,0)}


# ── Snake ─────────────────────────────────────────────────────────────────────
class Snake:
    def __init__(self, pid, sx, sy, color):
        self.player_id   = pid
        self.body        = [(sx,sy),(sx-1,sy),(sx-2,sy)]
        self.direction   = "RIGHT"
        self.health      = INITIAL_HEALTH
        self.color       = color
        self.alive       = True
        self.score       = 0
        # active effects: dict effect_name -> expiry timestamp
        self.effects     = {}   # e.g. {"speed_boost": 1714000000.0}
        self.has_shield  = False
        self.double_next = False
        self.frozen_until= 0.0

    def has_effect(self, name):
        exp = self.effects.get(name, 0)
        if exp and time.time() < exp:
            return True
        self.effects.pop(name, None)
        return False

    def apply_powerup(self, kind):
        dur = POWERUP_TYPES[kind]["duration"]
        exp = time.time() + dur
        self.effects[kind] = exp
        if kind == "shield":
            self.has_shield = True
        elif kind == "double_health":
            self.double_next = True

    def move(self, new_dir=None):
        now = time.time()
        frozen = now < self.frozen_until
        if not frozen and new_dir and new_dir in DIRECTIONS:
            dx,dy  = DIRECTIONS[new_dir]
            ox,oy  = DIRECTIONS[self.direction]
            if (dx,dy) != (-ox,-oy):
                self.direction = new_dir
        dx,dy    = DIRECTIONS[self.direction]
        new_head = (self.body[0][0]+dx, self.body[0][1]+dy)
        self.body.insert(0, new_head)
        self.body.pop()
        return new_head

    def grow(self):
        self.body.append(self.body[-1])

    def take_damage(self, dmg):
        if self.has_shield:
            self.has_shield = False
            self.effects.pop("shield", None)
            return   # absorbed
        self.health += dmg   # dmg is negative
        if self.health <= 0:
            self.health = 0
            self.alive  = False

    def to_dict(self):
        now = time.time()
        active = {k: round(v-now,1) for k,v in self.effects.items() if v>now}
        return {
            "player_id":   self.player_id,
            "body":        self.body,
            "direction":   self.direction,
            "health":      self.health,
            "color":       self.color,
            "alive":       self.alive,
            "score":       self.score,
            "effects":     active,
            "has_shield":  self.has_shield,
            "double_next": self.double_next,
        }


# ── Game Session ──────────────────────────────────────────────────────────────
class GameSession:
    def __init__(self):
        self.snakes    = {}
        self.pies      = []
        self.obstacles = []
        self.powerups  = []
        self.running   = False
        self.winner    = None
        self.start_time= None
        self.arena_name      = DEFAULT_ARENA
        self.last_bonus_spawn= 0.0   # timestamp of last bonus power-up wave
        self.lock            = threading.Lock()
        # _gen_obstacles called externally after arena_name is set

    def _occupied(self):
        occ = set()
        for s in self.snakes.values():
            occ.update(map(tuple, s.body))
        for o in self.obstacles: occ.add(tuple(o["pos"]))
        for p in self.pies:      occ.add(tuple(p["pos"]))
        for p in self.powerups:  occ.add(tuple(p["pos"]))
        return occ

    def _free(self):
        occ = self._occupied()
        while True:
            pos = (random.randint(2,GRID_W-3), random.randint(2,GRID_H-3))
            if pos not in occ: return pos

    def _gen_obstacles(self):
        """Place exactly 8 stable rocks per arena. Rocks never move or respawn."""
        self.obstacles = []
        arena = ARENAS.get(self.arena_name, ARENAS[DEFAULT_ARENA])
        # Use arena-specific positions for rocks
        for pos in arena["obstacles"]:
            self.obstacles.append({"pos": list(pos), "type": "rock"})
        # Fill up to 8 rocks total with random positions
        while len(self.obstacles) < OBSTACLE_COUNT:
            self.obstacles.append({"pos": list(self._free()), "type": "rock"})

    def add_pie(self):
        self.pies.append({"pos": list(self._free()),
                          "type": random.choice(list(PIE_TYPES))})

    def add_powerup(self):
        kind = random.choice(list(POWERUP_TYPES))
        self.powerups.append({"pos": list(self._free()), "type": kind})

    def add_player(self, pid, color):
        n  = len(self.snakes)
        sx = 6 if n == 0 else GRID_W-7
        self.snakes[pid] = Snake(pid, sx, GRID_H//2, color)

    # Returns (state_dict, list_of_powerup_events)
    def tick(self, pending_moves):
        events = []
        with self.lock:
            if not self.running:
                return self.state_dict(), events
            if time.time() - self.start_time >= TIME_LIMIT:
                self._end_time()
                return self.state_dict(), events

            for pid, sn in self.snakes.items():
                if not sn.alive: continue
                head = sn.move(pending_moves.pop(pid, None))

                # Wall collision — bounce back and reverse direction so the snake
                # moves away from the wall on the very next tick (-50 HP, once only)
                if not (0 <= head[0] < GRID_W and 0 <= head[1] < GRID_H):
                    sn.take_damage(-50)
                    sn.body[0] = sn.body[1]   # restore head inside grid
                    opposites = {"UP":"DOWN","DOWN":"UP","LEFT":"RIGHT","RIGHT":"LEFT"}
                    sn.direction         = opposites[sn.direction]
                    sn.pending_direction = sn.direction
                    continue

                # Obstacle collision
                for obs in self.obstacles:
                    if tuple(obs["pos"]) == head:
                        sn.take_damage(OBSTACLE_TYPES[obs["type"]]["damage"])
                        break

                # Pie collection
                for pie in list(self.pies):
                    if tuple(pie["pos"]) == head:
                        hp = PIE_TYPES[pie["type"]]["health"]
                        if sn.double_next and hp > 0:
                            hp *= 2
                            sn.double_next = False
                            sn.effects.pop("double_health", None)
                        sn.health = max(0, min(200, sn.health + hp))
                        if hp > 0:
                            sn.score += hp
                            sn.grow()
                        self.pies.remove(pie)
                        self.add_pie()
                        break

                # Power-up collection
                for pu in list(self.powerups):
                    if tuple(pu["pos"]) == head:
                        kind = pu["type"]
                        sn.apply_powerup(kind)
                        self.powerups.remove(pu)
                        self.add_powerup()
                        # Freeze effect targets the opponent
                        if kind == "freeze":
                            for opid, other in self.snakes.items():
                                if opid != pid and other.alive:
                                    other.frozen_until = time.time() + POWERUP_TYPES["freeze"]["duration"]
                        events.append({"pid": pid, "powerup": kind})
                        break

            # Snake vs snake collision
            bodies = {pid: set(map(tuple, s.body)) for pid, s in self.snakes.items()}
            for pid, sn in self.snakes.items():
                if not sn.alive: continue
                head = tuple(sn.body[0])
                for opid, other in self.snakes.items():
                    if opid == pid or not other.alive: continue
                    if head in bodies[opid]:
                        sn.take_damage(-30)

            # Win check
            alive = [p for p,s in self.snakes.items() if s.alive]
            if len(alive) <= 1:
                self.winner  = alive[0] if alive else "draw"
                self.running = False

            # Refill: always keep base power-up count on board
            while len(self.pies) < PIE_COUNT:          self.add_pie()
            while len(self.powerups) < POWERUP_COUNT:  self.add_powerup()

            # Bonus wave: every 10 seconds spawn 2-3 extra power-ups
            now = time.time()
            if self.last_bonus_spawn == 0.0:
                self.last_bonus_spawn = now   # initialise on first tick
            elif now - self.last_bonus_spawn >= POWERUP_SPAWN_INTERVAL:
                for _ in range(POWERUP_BONUS_COUNT):
                    self.add_powerup()
                self.last_bonus_spawn = now
                events.append({"pid": "__system__", "powerup": "bonus_wave"})

            return self.state_dict(), events

    def _end_time(self):
        self.running = False
        sc = {p: s.health for p,s in self.snakes.items()}
        self.winner = max(sc, key=sc.get) if sc else "draw"

    def state_dict(self):
        el = time.time() - self.start_time if self.start_time else 0
        return {
            "snakes":    {p: s.to_dict() for p,s in self.snakes.items()},
            "pies":      self.pies,
            "obstacles": self.obstacles,
            "powerups":  self.powerups,
            "running":   self.running,
            "winner":    self.winner,
            "time_left": max(0, TIME_LIMIT - el),
            "arena":     self.arena_name,
        }


# ── Server ────────────────────────────────────────────────────────────────────
class PithonServer:
    """
    Client states:
        "lobby"      – connected, waiting, can challenge or choose to watch
        "challenged" – involved in a pending challenge negotiation
        "in_game"    – active player in current match
        "viewer"     – opted in to watch current match
    """
    def __init__(self, port):
        self.port          = port
        self.clients       = {}   # uname -> {sock, state, color, p2p_port}
        self.lock          = threading.Lock()
        self.game          = GameSession()
        self.players       = []
        self.pending_moves = {}
        self.challenges    = {}   # challenger -> challenged
        self.game_running  = False
        self.win_counts    = {}   # username -> int (session wins)

    # ── Network helpers ───────────────────────────────────────────────────────
    def _send(self, sock, msg):
        try: sock.sendall((json.dumps(msg)+"\n").encode())
        except: pass

    def _send_to(self, uname, msg):
        with self.lock: info = self.clients.get(uname)
        if info: self._send(info["sock"], msg)

    def _broadcast(self, msg, exclude=None):
        with self.lock: targets = list(self.clients.items())
        for u, info in targets:
            if u != exclude: self._send(info["sock"], msg)

    def _broadcast_to_states(self, msg, states):
        with self.lock: targets = list(self.clients.items())
        for u, info in targets:
            if info["state"] in states: self._send(info["sock"], msg)

    def _lobby_snap(self):
        with self.lock:
            lobby  = [{"username":u,"color":i["color"]}
                       for u,i in self.clients.items() if i["state"]=="lobby"]
            online = list(self.clients.keys())
            gon    = self.game_running
            peer_info = {
                u: {"addr": i["addr"], "p2p_port": i["p2p_port"]}
                for u, i in self.clients.items()
            }
        with self.lock:
            wc = dict(self.win_counts)
        return {"type":"lobby_update","lobby":lobby,"online":online,
                "game_running":gon,"peer_info":peer_info,"win_counts":wc}

    def _push_lobby(self):
        snap = self._lobby_snap()
        self._broadcast(snap)

    # ── Main accept loop ──────────────────────────────────────────────────────
    def start(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("", self.port)); srv.listen(20)
        print(f"[SERVER] Πthon Arena listening on port {self.port}")
        threading.Thread(target=self._game_loop, daemon=True).start()
        while True:
            conn, addr = srv.accept()
            threading.Thread(target=self._handle_client,
                             args=(conn, addr), daemon=True).start()

    # ── Per-client thread ─────────────────────────────────────────────────────
    def _handle_client(self, conn, addr):
        username = None; buf = ""
        try:
            self._send(conn, {"type":"hello"})
            # Handshake
            while True:
                chunk = conn.recv(1024).decode(errors="ignore")
                if not chunk: return
                buf += chunk
                while "\n" in buf:
                    line, buf = buf.split("\n",1)
                    if not line.strip(): continue
                    msg = json.loads(line)
                    if msg.get("type") == "username":
                        uname = msg.get("username","").strip()
                        p2p_port = msg.get("p2p_port", 0)
                        with self.lock: taken = (not uname) or (uname in self.clients)
                        if taken:
                            self._send(conn,{"type":"username_error",
                                             "msg":"Username taken or invalid."})
                        else:
                            username = uname
                            with self.lock:
                                self.clients[username] = {
                                    "sock":     conn,
                                    "state":    "lobby",
                                    "color":    [0,200,100],
                                    "p2p_port": p2p_port,
                                    "addr":     addr[0],
                                }
                            self._send(conn,{"type":"username_ok","username":username})
                            print(f"[SERVER] '{username}' connected from {addr}")
                            break
                else: continue
                break

            # Send initial role + lobby state
            with self.lock: gon = self.game_running
            self._send(conn,{"type":"role","role":"lobby","game_running":gon})
            self._push_lobby()
            if gon:
                # Tell new client a game is running so they can choose to watch
                self._send(conn,{"type":"game_in_progress",
                                 "players": self.players,
                                 "state":   self.game.state_dict()})

            # Message loop
            while True:
                chunk = conn.recv(4096).decode(errors="ignore")
                if not chunk: break
                buf += chunk
                while "\n" in buf:
                    line, buf = buf.split("\n",1)
                    if line.strip():
                        self._handle_msg(username, json.loads(line))

        except Exception as e:
            print(f"[SERVER] {addr} error: {e}")
        finally:
            self._remove_client(username)

    # ── Message dispatch ──────────────────────────────────────────────────────
    def _handle_msg(self, username, msg):
        t = msg.get("type")

        # ── Lobby ─────────────────────────────────────────────────────────────
        if t == "set_color":
            with self.lock:
                if username in self.clients:
                    self.clients[username]["color"] = msg.get("color",[0,200,100])
            self._push_lobby()

        elif t == "watch":
            # Player voluntarily opts in to watch; only act if conditions are valid
            ok = False
            with self.lock:
                info = self.clients.get(username)
                if info and self.game_running and info["state"] == "lobby":
                    info["state"] = "viewer"
                    ok = True
            if ok:
                self._send_to(username, {"type": "role", "role": "viewer"})
                self._send_to(username, {"type": "game_state", "state": self.game.state_dict()})
                self._push_lobby()

        elif t == "challenge":
            target = msg.get("target")
            with self.lock:
                ss = self.clients.get(username,{}).get("state")
                ts = self.clients.get(target,{}).get("state")
                busy = (target in self.challenges.values() or
                        username in self.challenges or
                        target in self.challenges)
            if (ss != "lobby" or ts != "lobby" or busy
                    or target == username or self.game_running):
                self._send_to(username,{"type":"challenge_error",
                                         "msg":"Cannot challenge that player right now."})
                return
            with self.lock:
                self.challenges[username] = target
                self.clients[username]["state"] = "challenged"
                self.clients[target]["state"]   = "challenged"
            arena = msg.get("arena", DEFAULT_ARENA)
            if arena not in ARENAS: arena = DEFAULT_ARENA
            with self.lock:
                self.clients[username]["arena"] = arena
            self._send_to(target,  {"type":"challenge_received","from":username,"arena":arena})
            self._send_to(username,{"type":"challenge_sent","to":target,"arena":arena})
            self._push_lobby()

        elif t == "challenge_response":
            accepted = msg.get("accepted", False)
            challenger = None
            with self.lock:
                for c,tgt in self.challenges.items():
                    if tgt == username: challenger=c; break
            if not challenger: return
            if accepted:
                arena = self.clients.get(challenger,{}).get("arena", DEFAULT_ARENA)
                self._start_game(challenger, username, arena)
            else:
                with self.lock:
                    self.challenges.pop(challenger, None)
                    for u in [challenger, username]:
                        if u in self.clients: self.clients[u]["state"] = "lobby"
                self._send_to(challenger,{"type":"challenge_declined","by":username})
                self._send_to(username,  {"type":"challenge_cancel"})
                self._push_lobby()

        elif t == "cancel_challenge":
            with self.lock:
                tgt = self.challenges.pop(username, None)
                if username in self.clients: self.clients[username]["state"] = "lobby"
                if tgt and tgt in self.clients: self.clients[tgt]["state"] = "lobby"
            if tgt: self._send_to(tgt,{"type":"challenge_cancel"})
            self._push_lobby()

        # ── In-game ───────────────────────────────────────────────────────────
        elif t == "move":
            with self.lock:
                self.pending_moves[username] = msg.get("direction")

        # ── P2P Chat ──────────────────────────────────────────────────────────
        # For true peer-to-peer chat, the server acts only as a signaling relay.
        # The sender includes its p2p_port; the server forwards the sender's IP
        # and p2p_port to the target so the target can open a direct connection.
        # If the target has no p2p_port (e.g., behind NAT), the server falls
        # back to broadcasting the message normally.
        elif t == "chat_signal":
            target  = msg.get("target")        # specific recipient or None = all
            text    = msg.get("text","")[:200]
            ts      = time.strftime("%H:%M")
            with self.lock:
                sender_info = self.clients.get(username,{})
                sender_ip   = sender_info.get("addr","")
                sender_p2p  = sender_info.get("p2p_port",0)
                target_info = self.clients.get(target,{}) if target else {}
                target_p2p  = target_info.get("p2p_port",0)

            if target and target_p2p:
                # Signal the target to connect directly to sender
                self._send_to(target,{
                    "type":     "p2p_chat_signal",
                    "from":     username,
                    "text":     text,
                    "time":     ts,
                    "peer_ip":  sender_ip,
                    "peer_port":sender_p2p,
                })
            else:
                # Fallback: server relays to everyone (or just target)
                relay = {"type":"chat","username":username,"text":text,"time":ts,"relayed":True}
                if target:
                    self._send_to(target, relay)
                else:
                    self._broadcast(relay)
            # Always echo back to sender's own chat panel
            self._send_to(username,{"type":"chat","username":username,
                                     "text":text,"time":ts,"echo":True})

        elif t == "chat":
            # Fallback plain broadcast chat (used when P2P is not set up)
            text = msg.get("text","")[:200]
            ts   = time.strftime("%H:%M")
            self._broadcast({"type":"chat","username":username,"text":text,"time":ts})

        elif t == "cheer":
            self._broadcast({"type":"cheer","from":username,
                              "target":msg.get("target","")})

    # ── Game lifecycle ────────────────────────────────────────────────────────
    def _start_game(self, p1, p2, arena=DEFAULT_ARENA):
        with self.lock:
            self.challenges.pop(p1, None)
            c1 = self.clients[p1]["color"]
            c2 = self.clients[p2]["color"]
            for u in [p1,p2]: self.clients[u]["state"] = "in_game"
            # All other lobby/challenged users stay in "lobby";
            # they will receive game_in_progress and can CHOOSE to watch.
            self.players      = [p1, p2]
            self.game             = GameSession()
            self.game.arena_name  = arena
            self.game._gen_obstacles()
            self.game_running = True

        self.game.add_player(p1, c1)
        self.game.add_player(p2, c2)
        for _ in range(5):  self.game.add_pie()
        for _ in range(POWERUP_COUNT): self.game.add_powerup()
        self.game.running    = True
        self.game.start_time = time.time()

        # Send role:in_game to players BEFORE game_start so self.role is correct
        # when movement keys are checked. Without this the client stays on "lobby"
        # role and all key presses are silently ignored.
        self._send_to(p1, {"type": "role", "role": "in_game", "game_running": True})
        self._send_to(p2, {"type": "role", "role": "in_game", "game_running": True})

        start_msg = {"type":"game_start","players":[p1,p2],
                     "grid":{"w":GRID_W,"h":GRID_H,"cell":CELL},
                     "time_limit":TIME_LIMIT,"arena":arena}
        self._broadcast_to_states(start_msg, {"in_game","viewer"})
        # Notify lobby users that a game started; they can opt to watch
        self._broadcast_to_states(
            {"type":"game_in_progress","players":[p1,p2],
             "arena":arena,"state":self.game.state_dict()}, {"lobby"})
        print(f"[SERVER] Game started: {p1} vs {p2}")

    def _reset_lobby(self):
        with self.lock:
            self.game_running = False
            self.players      = []
            self.pending_moves= {}
            users = list(self.clients.items())
            for info in self.clients.values():
                info["state"] = "lobby"
        # Send role:lobby to every client so they leave the over/playing screen
        for uname, info in users:
            self._send(info["sock"], {"type": "role", "role": "lobby", "game_running": False})
        self._push_lobby()
        print("[SERVER] Lobby reset — ready for new match.")

    def _remove_client(self, username):
        if not username: return
        with self.lock:
            self.clients.pop(username, None)
            tgt = self.challenges.pop(username, None)
            if tgt and tgt in self.clients: self.clients[tgt]["state"] = "lobby"
            for c,t in list(self.challenges.items()):
                if t == username:
                    self.challenges.pop(c)
                    if c in self.clients: self.clients[c]["state"] = "lobby"
            was_player = username in self.players and self.game_running

        if was_player:
            remaining = [p for p in self.players if p != username]
            winner    = remaining[0] if remaining else "draw"
            self.game.running = False
            self.game.winner  = winner
            self._broadcast({"type":"game_over","winner":winner,
                              "reason":f"{username} disconnected",
                              "state":self.game.state_dict()})
            self.game_running = False
            threading.Thread(target=lambda:(time.sleep(5),self._reset_lobby()),
                             daemon=True).start()

        self._broadcast({"type":"user_left","username":username})
        self._push_lobby()
        print(f"[SERVER] '{username}' disconnected")

    # ── Game loop ─────────────────────────────────────────────────────────────
    def _game_loop(self):
        while True:
            # Adaptive tick: use FAST_TICK if any alive snake has speed_boost active
            sleep_time = TICK_RATE
            if self.game_running:
                for sn in self.game.snakes.values():
                    if sn.alive and sn.has_effect("speed_boost"):
                        sleep_time = FAST_TICK
                        break
            time.sleep(sleep_time)
            if not self.game_running: continue
            with self.lock:
                moves = dict(self.pending_moves)
                self.pending_moves.clear()
            state, events = self.game.tick(moves)
            msg = {"type":"game_state","state":state}
            self._broadcast_to_states(msg, {"in_game","viewer"})
            # Powerup event notifications
            for ev in events:
                self._broadcast({"type":"powerup_collected",
                                  "player":ev["pid"],"powerup":ev["powerup"]})
            if not state["running"] and state["winner"] and self.game_running:
                w = state["winner"]
                if w and w != "draw":
                    with self.lock:
                        self.win_counts[w] = self.win_counts.get(w, 0) + 1
                self._broadcast({"type":"game_over","winner":w,
                                  "state":state})
                self.game_running = False
                threading.Thread(target=lambda:(time.sleep(5),self._reset_lobby()),
                                 daemon=True).start()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python server.py <port>")
        sys.exit(1)
    PithonServer(int(sys.argv[1])).start()
