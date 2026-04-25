"""
Cobra Arena - Client
EECE 350 - Computing Networks, AUB Spring 2026

New in this version:
  - 5 arenas with background images (Desert, Jungle, Cave, Swamp, Temple)
  - Arena picker shown before sending a challenge
  - Snake skin per arena: Horned Viper / Green Tree Python / Cave Snake / Anaconda / King Cobra
  - Spectator "Watch" button visible directly in lobby when game is running
  - Spectators can chat and cheer (1/2) same as before
"""

import socket, threading, json, sys, time
import pygame

# ── Layout ────────────────────────────────────────────────────────────────────
CELL    = 20
GRID_W  = 40
GRID_H  = 30
PANEL_W = 310
WIN_W   = GRID_W*CELL + PANEL_W
WIN_H   = GRID_H*CELL
FPS     = 60

# ── Colors ────────────────────────────────────────────────────────────────────
BG       = (15,  20,  30)
PANEL_BG = (20,  26,  40)
GRID_C   = (25,  32,  45)
WHITE    = (255, 255, 255)
GRAY     = (160, 160, 160)
DGRAY    = (55,  62,  80)
GREEN    = (30,  180,  60)
BLUE     = (0,   160,  80)
RED      = (220,  50,  50)
YELLOW   = (255, 220,   0)
PURPLE   = (160,  30, 220)
ORANGE   = (255, 130,  30)
CYAN     = (0,   220, 220)
CHAT_BG  = (28,  35,  55)

PIE_COLORS  = {"apple":RED,"golden_pie":YELLOW,"poison":PURPLE}
PIE_LABELS  = {"apple":"A","golden_pie":"G","poison":"P"}
OBS_COLORS  = {"rock":(100,100,100),"fire":(255,100,0)}
OBS_LABELS  = {"rock":"R","fire":"F"}
PU_COLORS   = {"speed_boost":(0,255,200),"shield":(0,180,255),
               "freeze":(100,200,255),"double_health":(255,215,0)}
PU_LABELS   = {"speed_boost":"SPD","shield":"SHD",
               "freeze":"FRZ","double_health":"2xH"}
PU_DESC     = {
    "speed_boost":   "Speed Boost (5 s)",
    "shield":        "Shield (absorbs 1 hit)",
    "freeze":        "Freeze Opponent (3 s)",
    "double_health": "Double Next Pie (15 s)",
}

SNAKE_PALETTE = [
    (0,210,100),(0,140,255),(220,60,60),(255,200,0),
    (200,0,200),(0,220,220),(255,140,0),(140,255,0),
]

# ── Arena definitions (must match server) ─────────────────────────────────────
ARENAS = ["Desert Dunes","Jungle Canopy","Mountain Cave","Swamp Marsh","Rainforest Temple"]

ARENA_FILES = {
    "Desert Dunes":       "arena_desert.png",
    "Jungle Canopy":      "arena_jungle.png",
    "Mountain Cave":      "arena_cave.png",
    "Swamp Marsh":        "arena_swamp.png",
    "Rainforest Temple":  "arena_temple.png",
}

ARENA_COLORS = {
    "Desert Dunes":       (220, 185,  90),
    "Jungle Canopy":      ( 40, 140,  50),
    "Mountain Cave":      ( 80,  85,  95),
    "Swamp Marsh":        ( 70, 110,  60),
    "Rainforest Temple":  ( 50, 110,  70),
}

# Snake skin: body color + marking color + pattern type
SNAKE_SKINS = {
    "horned_viper":       {"body":(210,190,140),"mark":(120, 85, 50),"pat":"zigzag"},
    "green_tree_python":  {"body":( 50,200, 60),"mark":(220,200, 40),"pat":"dots"},
    "cave_snake":         {"body":(130,125,120),"mark":( 65, 58, 52),"pat":"rough"},
    "anaconda":           {"body":( 80,120, 60),"mark":( 40, 65, 30),"pat":"blotch"},
    "king_cobra":         {"body":( 70, 90, 40),"mark":(200,170, 30),"pat":"bands"},
}

ARENA_SKIN = {
    "Desert Dunes":       "horned_viper",
    "Jungle Canopy":      "green_tree_python",
    "Mountain Cave":      "cave_snake",
    "Swamp Marsh":        "anaconda",
    "Rainforest Temple":  "king_cobra",
}


# ── P2P chat server ───────────────────────────────────────────────────────────
class P2PChatServer(threading.Thread):
    def __init__(self, on_msg):
        super().__init__(daemon=True)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("", 0))
        self.port = self.sock.getsockname()[1]
        self.sock.listen(5)
        self.on_msg = on_msg

    def run(self):
        while True:
            try:
                conn, _ = self.sock.accept()
                threading.Thread(target=self._recv, args=(conn,), daemon=True).start()
            except: break

    def _recv(self, conn):
        buf = ""
        try:
            while True:
                data = conn.recv(1024).decode(errors="ignore")
                if not data: break
                buf += data
                while "\n" in buf:
                    line, buf = buf.split("\n", 1)
                    if line.strip(): self.on_msg(json.loads(line))
        except: pass
        finally: conn.close()


# ── Server connection ─────────────────────────────────────────────────────────
class Net(threading.Thread):
    def __init__(self, host, port, on_msg):
        super().__init__(daemon=True)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.connect((host, port))
        self.on_msg = on_msg
        self._buf = ""
        self._lk  = threading.Lock()

    def run(self):
        while True:
            try:
                data = self.sock.recv(4096).decode(errors="ignore")
                if not data: break
                self._buf += data
                while "\n" in self._buf:
                    line, self._buf = self._buf.split("\n", 1)
                    if line.strip(): self.on_msg(json.loads(line))
            except: break

    def send(self, msg):
        with self._lk:
            try: self.sock.sendall((json.dumps(msg)+"\n").encode())
            except: pass


# ── UI helpers ────────────────────────────────────────────────────────────────
def txt(surf, font, text, pos, color=WHITE, center=False):
    s = font.render(str(text), True, color)
    x, y = pos
    if center: x -= s.get_width()//2
    surf.blit(s, (x, y))

def btn(surf, font, label, rect, color=GREEN, tc=(15,20,30), hover=False):
    c = tuple(min(255,v+30) for v in color) if hover else color
    pygame.draw.rect(surf, c, rect, border_radius=8)
    s = font.render(label, True, tc)
    surf.blit(s,(rect.centerx-s.get_width()//2, rect.centery-s.get_height()//2))

def mhover(rect):
    return rect.collidepoint(pygame.mouse.get_pos())


# ── Snake Design Screen ───────────────────────────────────────────────────────
def design_screen(screen, clock, username):
    fb = pygame.font.SysFont("Arial",28,bold=True)
    fm = pygame.font.SysFont("Arial",20,bold=True)
    fs = pygame.font.SysFont("Arial",17)

    color    = list(SNAKE_PALETTE[0])
    dirs     = ["UP","DOWN","LEFT","RIGHT"]
    bindings = [pygame.K_UP,pygame.K_DOWN,pygame.K_LEFT,pygame.K_RIGHT]
    waiting  = None
    tab      = "color"

    while True:
        screen.fill(BG)
        cx = WIN_W//2
        txt(screen,fb,"🎨  Snake Designer",(cx,28),GREEN,center=True)
        txt(screen,fs,f"Player: {username}",(cx,68),GRAY,center=True)

        for i,(label,tid) in enumerate([("🎨 Snake Color","color"),("⌨  Key Bindings","keys")]):
            r = pygame.Rect(cx-200+i*210,100,190,38)
            col = GREEN if tab==tid else DGRAY
            btn(screen,fm,label,r,color=col,tc=BG if tab==tid else WHITE,hover=mhover(r))

        if tab=="color":
            txt(screen,fm,"Choose your snake color:",(cx,158),WHITE,center=True)
            for idx,col in enumerate(SNAKE_PALETTE):
                row,c2 = divmod(idx,4)
                rx = cx-170+c2*90; ry = 195+row*90
                r  = pygame.Rect(rx,ry,72,72)
                pygame.draw.rect(screen,col,r,border_radius=12)
                if list(col)==color:
                    pygame.draw.rect(screen,WHITE,r,3,border_radius=12)
                if mhover(r):
                    pygame.draw.rect(screen,GRAY,r,2,border_radius=12)
            txt(screen,fm,"Preview:",(cx,415),GRAY,center=True)
            for i in range(6):
                shade = max(40,255-i*38)
                sc = tuple(min(255,int(c*shade/255)) for c in color)
                pygame.draw.rect(screen,sc,pygame.Rect(cx-135+i*46,445,42,42),border_radius=7)
        else:
            txt(screen,fm,"Click a row then press a key:",(cx,158),WHITE,center=True)
            for i,(d,k) in enumerate(zip(dirs,bindings)):
                y   = 200+i*68
                col = YELLOW if waiting==i else WHITE
                txt(screen,fm,f"{d}:",(cx-160,y+6),GRAY)
                kr  = pygame.Rect(cx-20,y,210,48)
                pygame.draw.rect(screen,DGRAY if waiting!=i else (40,50,70),kr,border_radius=8)
                pygame.draw.rect(screen,YELLOW if waiting==i else DGRAY,kr,2,border_radius=8)
                txt(screen,fm,pygame.key.name(k).upper(),(kr.centerx,kr.centery-9),col,center=True)
            if waiting is not None:
                txt(screen,fs,"Press any key to assign…",(cx,480),YELLOW,center=True)

        confirm = pygame.Rect(cx-120,WIN_H-68,240,48)
        btn(screen,fm,"✔  Confirm & Enter Lobby",confirm,color=GREEN,hover=mhover(confirm))
        pygame.display.flip(); clock.tick(FPS)

        for ev in pygame.event.get():
            if ev.type==pygame.QUIT: pygame.quit(); sys.exit()
            if ev.type==pygame.MOUSEBUTTONDOWN:
                mx,my=ev.pos
                for i,(_,tid) in enumerate([("c","color"),("k","keys")]):
                    r=pygame.Rect(cx-200+i*210,100,190,38)
                    if r.collidepoint(mx,my): tab=tid; waiting=None
                if tab=="color":
                    for idx,col in enumerate(SNAKE_PALETTE):
                        row,c2=divmod(idx,4)
                        r=pygame.Rect(cx-170+c2*90,195+row*90,72,72)
                        if r.collidepoint(mx,my): color=list(col)
                if tab=="keys":
                    for i in range(4):
                        kr=pygame.Rect(cx-20,200+i*68,210,48)
                        if kr.collidepoint(mx,my): waiting=i; break
                if confirm.collidepoint(mx,my):
                    return color, {bindings[i]:dirs[i] for i in range(4)}
            if ev.type==pygame.KEYDOWN and tab=="keys" and waiting is not None:
                bindings[waiting]=ev.key; waiting=None


# ── Arena Picker Screen ───────────────────────────────────────────────────────
def arena_screen(screen, clock, arena_images):
    """Show arena picker. Returns chosen arena name."""
    fb = pygame.font.SysFont("Arial",26,bold=True)
    fm = pygame.font.SysFont("Arial",18,bold=True)
    fs = pygame.font.SysFont("Arial",14)

    selected = 0
    THUMB_W, THUMB_H = 200, 130
    cols = 3
    pad  = 30

    # Pre-scale thumbs
    thumbs = []
    for name in ARENAS:
        img = arena_images.get(name)
        if img:
            thumbs.append(pygame.transform.scale(img, (THUMB_W, THUMB_H)))
        else:
            surf = pygame.Surface((THUMB_W, THUMB_H))
            surf.fill(ARENA_COLORS.get(name, (60,60,80)))
            thumbs.append(surf)

    while True:
        screen.fill(BG)
        cx = WIN_W//2
        txt(screen,fb,"🏟  Choose Your Arena",(cx,22),GREEN,center=True)
        txt(screen,fs,"Click an arena then press CONFIRM",(cx,58),GRAY,center=True)

        for idx, name in enumerate(ARENAS):
            row, col = divmod(idx, cols)
            total_w  = cols*THUMB_W + (cols-1)*pad
            x0       = cx - total_w//2
            x = x0 + col*(THUMB_W+pad)
            y = 85 + row*(THUMB_H+60)

            border_col = GREEN if idx==selected else DGRAY
            pygame.draw.rect(screen, border_col,
                             pygame.Rect(x-4,y-4,THUMB_W+8,THUMB_H+8), border_radius=8)
            screen.blit(thumbs[idx], (x, y))

            # Arena name
            skin_name = ARENA_SKIN.get(name,"")
            txt(screen,fm,name,(x+THUMB_W//2, y+THUMB_H+6),WHITE,center=True)
            txt(screen,fs,skin_name,(x+THUMB_W//2, y+THUMB_H+24),GRAY,center=True)

            if idx==selected:
                pygame.draw.rect(screen, GREEN,
                                 pygame.Rect(x-4,y-4,THUMB_W+8,THUMB_H+8), 3, border_radius=8)

        confirm = pygame.Rect(cx-110, WIN_H-56, 220, 44)
        btn(screen,fm,"✔  Confirm Arena",confirm,color=GREEN,hover=mhover(confirm))
        pygame.display.flip(); clock.tick(FPS)

        for ev in pygame.event.get():
            if ev.type==pygame.QUIT: pygame.quit(); sys.exit()
            if ev.type==pygame.MOUSEBUTTONDOWN:
                mx,my = ev.pos
                for idx, name in enumerate(ARENAS):
                    row, col = divmod(idx, cols)
                    total_w  = cols*THUMB_W + (cols-1)*pad
                    x0       = cx - total_w//2
                    x = x0 + col*(THUMB_W+pad)
                    y = 85 + row*(THUMB_H+60)
                    if pygame.Rect(x,y,THUMB_W,THUMB_H).collidepoint(mx,my):
                        selected = idx
                if confirm.collidepoint(mx,my):
                    return ARENAS[selected]


# ── Snake segment renderer ────────────────────────────────────────────────────
def draw_snake_segment(surf, skin_name, color_override, seg_idx, rect, is_head, has_shield):
    """
    Always uses color_override (the player's chosen color) as the base body.
    The arena skin only adds a pattern/marking on top using a darkened or
    lightened derivative of that same base color — so both snakes remain
    visually distinct regardless of arena.
    """
    base_color = tuple(color_override)  # player-chosen color is always the body

    # Shade gradient head→tail using the player's own color
    shade = max(40, 255 - seg_idx * 6)
    base  = tuple(min(255, int(c * shade / 255)) for c in base_color)
    pygame.draw.rect(surf, base, rect, border_radius=4)

    # Derive pattern colors from the player's base color (never hardcoded)
    dark_mark  = tuple(max(0,   int(c * 0.45)) for c in base_color)  # strongly darkened
    light_mark = tuple(min(255, int(c * 1.35)) for c in base_color)  # brightened accent
    gold_mark  = tuple(min(255, int(c * 0.6 + a * 0.4))              # blend toward gold
                       for c, a in zip(base_color, (220, 185, 40)))

    skin = SNAKE_SKINS.get(skin_name, {})
    pat  = skin.get("pat", "plain")

    # Draw arena-themed pattern on top of the base color
    if pat == "zigzag" and seg_idx % 3 == 0:
        # Desert: brown-ish zigzag stripe across middle
        pygame.draw.rect(surf, dark_mark,
            pygame.Rect(rect.x+2, rect.y+rect.h//3, rect.w-4, rect.h//3))
        # Lighter highlight edge on stripe
        pygame.draw.rect(surf, light_mark,
            pygame.Rect(rect.x+2, rect.y+rect.h//3, rect.w-4, 2))

    elif pat == "dots" and seg_idx % 4 == 0:
        # Jungle: bright accent dot
        pygame.draw.circle(surf, light_mark, rect.center, max(2, CELL//5))

    elif pat == "rough":
        # Cave: dark cracked border outline all segments
        pygame.draw.rect(surf, dark_mark, rect, 2, border_radius=4)
        if seg_idx % 4 == 0:
            # Extra inner rough patch
            pygame.draw.rect(surf, dark_mark,
                pygame.Rect(rect.x+4, rect.y+4, rect.w-8, rect.h-8), 1)

    elif pat == "blotch" and seg_idx % 3 == 1:
        # Swamp: muddy dark blotch
        pygame.draw.rect(surf, dark_mark,
            pygame.Rect(rect.x+3, rect.y+3, rect.w-6, rect.h-6), border_radius=3)

    elif pat == "bands" and seg_idx % 2 == 0:
        # Temple: alternating dark band + thin gold accent
        pygame.draw.rect(surf, dark_mark,
            pygame.Rect(rect.x, rect.y+rect.h//4, rect.w, rect.h//2))
        pygame.draw.rect(surf, gold_mark,
            pygame.Rect(rect.x, rect.y+rect.h//4, rect.w, 2))
        pygame.draw.rect(surf, gold_mark,
            pygame.Rect(rect.x, rect.y+rect.h//4+rect.h//2-2, rect.w, 2))

    # Head details
    if is_head:
        if has_shield:
            pygame.draw.rect(surf, CYAN, rect, 2, border_radius=4)
        # Eyes — white with dark pupil
        el = pygame.Rect(rect.x+4, rect.y+4, 4, 4)
        er = pygame.Rect(rect.x+rect.w-8, rect.y+4, 4, 4)
        pygame.draw.rect(surf, WHITE, el)
        pygame.draw.rect(surf, WHITE, er)
        pygame.draw.rect(surf, (20,20,20), pygame.Rect(el.x+1,el.y+1,2,2))
        pygame.draw.rect(surf, (20,20,20), pygame.Rect(er.x+1,er.y+1,2,2))



# ── Pixel sprite drawers ──────────────────────────────────────────────────────

def draw_sprite_rock(surf, cx, cy, s=CELL):
    """Jagged boulder with highlight."""
    # Main body — dark gray rounded blob
    r = s // 2 - 2
    pygame.draw.circle(surf, (90, 88, 85),  (cx, cy+2), r)
    pygame.draw.circle(surf, (110,108,104), (cx, cy+2), r-2)
    # Cracks
    pygame.draw.line(surf, (60,58,55), (cx-3, cy-2), (cx+1, cy+4), 1)
    pygame.draw.line(surf, (60,58,55), (cx+2, cy-3), (cx+4, cy+2), 1)
    # Highlight
    pygame.draw.circle(surf, (160,155,150), (cx-3, cy-3), r//3)

def draw_sprite_fire(surf, cx, cy, s=CELL):
    """Three-tongue flame."""
    # Outer flame (orange)
    for dx, ht in [(-3,10),(0,13),(3,9)]:
        pts = [
            (cx+dx,     cy+s//2-2),
            (cx+dx-3,   cy+s//2-2-ht//2),
            (cx+dx,     cy+s//2-2-ht),
            (cx+dx+3,   cy+s//2-2-ht//2),
        ]
        pygame.draw.polygon(surf, (230, 100, 20), pts)
    # Inner flame (yellow)
    for dx, ht in [(-2,6),(0,8),(2,5)]:
        pts = [
            (cx+dx,     cy+s//2-2),
            (cx+dx-2,   cy+s//2-2-ht//2),
            (cx+dx,     cy+s//2-2-ht),
            (cx+dx+2,   cy+s//2-2-ht//2),
        ]
        pygame.draw.polygon(surf, (255, 220, 60), pts)

def draw_sprite_apple(surf, cx, cy, s=CELL):
    """Red apple with leaf and shine."""
    r = s//2 - 3
    # Body
    pygame.draw.circle(surf, (200, 40, 40), (cx, cy+2), r)
    pygame.draw.circle(surf, (230, 60, 60), (cx, cy+2), r-1)
    # Stem
    pygame.draw.line(surf, (100, 70, 30), (cx, cy+2-r), (cx+2, cy+2-r-4), 2)
    # Leaf
    pygame.draw.ellipse(surf, (50, 180, 50),
        pygame.Rect(cx+1, cy+2-r-5, 6, 4))
    # Shine
    pygame.draw.circle(surf, (255, 160, 160), (cx-r//2+1, cy+2-r//2), 2)

def draw_sprite_golden_pie(surf, cx, cy, s=CELL):
    """Golden pie with crust and filling."""
    r = s//2 - 3
    # Crust (dark gold)
    pygame.draw.circle(surf, (180, 130, 20), (cx, cy+1), r)
    # Filling (bright gold)
    pygame.draw.circle(surf, (240, 200, 50), (cx, cy+1), r-2)
    # Cross lines on top
    pygame.draw.line(surf, (160, 110, 10), (cx-r+2, cy+1), (cx+r-2, cy+1), 1)
    pygame.draw.line(surf, (160, 110, 10), (cx, cy+1-r+2), (cx, cy+1+r-2), 1)
    # Shine
    pygame.draw.circle(surf, (255, 240, 150), (cx-2, cy-2), 2)

def draw_sprite_poison(surf, cx, cy, s=CELL):
    """Purple flask / potion bottle."""
    # Bottle body
    pygame.draw.ellipse(surf, (130, 20, 160),
        pygame.Rect(cx-4, cy-2, 9, 10))
    pygame.draw.ellipse(surf, (170, 60, 200),
        pygame.Rect(cx-3, cy-1, 7, 8))
    # Neck
    pygame.draw.rect(surf, (130, 20, 160),
        pygame.Rect(cx-2, cy-7, 5, 6))
    # Cork
    pygame.draw.rect(surf, (180, 140, 80),
        pygame.Rect(cx-2, cy-9, 5, 3))
    # Bubbles inside
    pygame.draw.circle(surf, (200, 100, 230), (cx-1, cy+3), 1)
    pygame.draw.circle(surf, (200, 100, 230), (cx+2, cy+1), 1)

def draw_sprite_lightning(surf, cx, cy, s=CELL):
    """Yellow lightning bolt for Speed Boost."""
    pts = [
        (cx+3, cy-s//2+4),
        (cx-1, cy),
        (cx+3, cy),
        (cx-3, cy+s//2-4),
        (cx+1, cy+1),
        (cx-3, cy+1),
    ]
    pygame.draw.polygon(surf, (255, 220, 0),  pts)
    pygame.draw.polygon(surf, (255, 255, 100), [
        (cx+2, cy-s//2+5),(cx, cy-1),(cx+2, cy-1)
    ])

def draw_sprite_shield(surf, cx, cy, s=CELL):
    """Blue kite shield."""
    r = s//2 - 2
    pts = [
        (cx,    cy-r),
        (cx+r,  cy-r+3),
        (cx+r,  cy+2),
        (cx,    cy+r+1),
        (cx-r,  cy+2),
        (cx-r,  cy-r+3),
    ]
    pygame.draw.polygon(surf, (30, 100, 210),  pts)
    pygame.draw.polygon(surf, (80, 160, 255),  pts, 2)
    # Cross emblem
    pygame.draw.line(surf, (180, 210, 255), (cx, cy-r+3), (cx, cy+r-1), 2)
    pygame.draw.line(surf, (180, 210, 255), (cx-r+3, cy), (cx+r-3, cy), 2)

def draw_sprite_snowflake(surf, cx, cy, s=CELL):
    """Ice-blue snowflake for Freeze."""
    col  = (140, 210, 255)
    col2 = (200, 240, 255)
    r = s//2 - 3
    for angle_deg in [0, 60, 120]:
        import math
        angle = math.radians(angle_deg)
        dx = int(r * math.cos(angle))
        dy = int(r * math.sin(angle))
        pygame.draw.line(surf, col, (cx-dx, cy-dy), (cx+dx, cy+dy), 2)
        # Small ticks
        for sx, sy in [(cx+dx, cy+dy), (cx-dx, cy-dy)]:
            pygame.draw.line(surf, col2, (sx-2, sy-2), (sx+2, sy+2), 1)
            pygame.draw.line(surf, col2, (sx+2, sy-2), (sx-2, sy+2), 1)
    pygame.draw.circle(surf, col2, (cx, cy), 2)

def draw_sprite_double_heart(surf, cx, cy, s=CELL):
    """Two small overlapping gold hearts for Double Health."""
    def mini_heart(x, y, c):
        pygame.draw.circle(surf, c, (x-2, y-1), 3)
        pygame.draw.circle(surf, c, (x+2, y-1), 3)
        pts = [(x-5,y),(x,y+5),(x+5,y),(x,y-1)]
        pygame.draw.polygon(surf, c, pts)
    mini_heart(cx-3, cy-1, (220, 180, 20))
    mini_heart(cx+3, cy+1, (255, 215, 50))

# ── Main Client ───────────────────────────────────────────────────────────────
class Client:
    def __init__(self, host, port):
        pygame.init()
        self.screen = pygame.display.set_mode((WIN_W,WIN_H))
        pygame.display.set_caption("Cobra Arena")
        self.clock  = pygame.time.Clock()
        self.host   = host

        # ── Assets ───────────────────────────────────────────────────────────
        try:
            raw = pygame.image.load("cobra_home_bg.png").convert()
            self.bg_image = pygame.transform.scale(raw, (WIN_W, WIN_H))
        except:
            self.bg_image = None

        # Arena background images (full size for board, thumbnail for picker)
        self.arena_images = {}
        for name, fname in ARENA_FILES.items():
            try:
                img = pygame.image.load(fname).convert()
                self.arena_images[name] = img
            except:
                self.arena_images[name] = None

        # Pre-scale arena board backgrounds to board size
        board_w = GRID_W * CELL
        board_h = GRID_H * CELL
        self.arena_bg = {}
        for name, img in self.arena_images.items():
            if img:
                self.arena_bg[name] = pygame.transform.scale(img, (board_w, board_h))
            else:
                surf = pygame.Surface((board_w, board_h))
                surf.fill(ARENA_COLORS.get(name, (40,50,60)))
                self.arena_bg[name] = surf

        pygame.mixer.init()
        try:
            self.snd_gameover = pygame.mixer.Sound("cobra_game_over.wav")
        except:
            self.snd_gameover = None

        self.fb = pygame.font.SysFont("Arial",32,bold=True)
        self.fm = pygame.font.SysFont("Arial",22,bold=True)
        self.fs = pygame.font.SysFont("Arial",17)
        self.ft = pygame.font.SysFont("Arial",14)

        # P2P
        self.p2p_srv = P2PChatServer(self._on_p2p_chat)
        self.p2p_srv.start()
        self.peer_info  = {}
        self.win_counts = {}

        # State
        self.phase          = "login"
        self.username       = None
        self.my_color       = list(SNAKE_PALETTE[0])
        self.key_map        = {pygame.K_UP:"UP",pygame.K_DOWN:"DOWN",
                               pygame.K_LEFT:"LEFT",pygame.K_RIGHT:"RIGHT"}
        self.role           = "lobby"
        self.lobby_list     = []
        self.online         = []
        self.game_state     = None
        self.current_arena  = "Desert Dunes"
        self.winner         = None
        self.over_reason    = ""
        self.chat_log       = []
        self.cheers         = []
        self.chat_input     = ""
        self.chat_active    = False
        self.err_msg        = ""
        self.input_buf      = ""
        self.challenge_from = None
        self.challenge_to   = None
        self.challenge_arena= "Desert Dunes"
        self.challenge_err  = ""
        self.pu_events      = []
        self.game_in_prog   = False
        self.game_prog_players = []
        self._design_done   = False

        self.net = Net(host, port, self._on_msg)
        self.net.start()
        self._run()

    # ── P2P ──────────────────────────────────────────────────────────────────
    def _on_p2p_chat(self, msg):
        if msg.get("type") == "p2p_direct_chat":
            self._append_chat(msg.get("from","?"), msg.get("text",""), msg.get("time",""))

    def _append_chat(self, user, text, ts=""):
        self.chat_log.append({"username":user,"text":text,"time":ts})
        if len(self.chat_log)>150: self.chat_log.pop(0)

    # ── Message handler ───────────────────────────────────────────────────────
    def _on_msg(self, msg):
        t = msg.get("type")
        if   t=="hello": pass
        elif t=="username_error": self.err_msg=msg["msg"]
        elif t=="username_ok":    self.username=msg["username"]
        elif t=="role":
            self.role = msg["role"]
            if msg["role"]=="lobby":
                if not self._design_done and self.username:
                    self.phase = "design_pending"
                else:
                    self.phase = "lobby"
            elif msg["role"]=="viewer":
                self.phase = "playing"
            elif msg["role"]=="in_game":
                self.role = "in_game"
            self.game_in_prog = msg.get("game_running", False)
        elif t=="lobby_update":
            self.lobby_list = msg.get("lobby",[])
            self.online     = msg.get("online",[])
            self.peer_info  = msg.get("peer_info",{})
            self.win_counts = msg.get("win_counts",{})
        elif t=="game_in_progress":
            self.game_in_prog      = True
            self.game_prog_players = msg.get("players",[])
            self.current_arena     = msg.get("arena","Desert Dunes")
            if self.phase=="lobby":
                self.phase="watch_prompt"
        elif t=="challenge_sent":
            self.challenge_to    = msg["to"]
            self.challenge_arena = msg.get("arena","Desert Dunes")
            self.challenge_err   = ""
            self.phase           = "waiting_response"
        elif t=="challenge_received":
            self.challenge_from  = msg["from"]
            self.challenge_arena = msg.get("arena","Desert Dunes")
            self.phase           = "challenged"
        elif t=="challenge_error":
            self.challenge_err = msg["msg"]
        elif t=="challenge_declined":
            self.challenge_to  = None
            self.challenge_err = f"{msg['by']} declined."
            self.phase         = "lobby"
        elif t=="challenge_cancel":
            self.challenge_from = self.challenge_to = None
            self.phase          = "lobby"
        elif t=="game_start":
            self.current_arena = msg.get("arena","Desert Dunes")
            self.phase="playing"; self.winner=None; self.over_reason=""; self.game_state=None
        elif t=="game_state":
            self.game_state = msg["state"]
            self.current_arena = msg["state"].get("arena", self.current_arena)
        elif t=="game_over":
            self.winner      = msg["winner"]
            self.over_reason = msg.get("reason","")
            self.game_state  = msg["state"]
            self.phase       = "over"
            if (self.snd_gameover and self.winner
                    and self.winner != self.username
                    and self.winner != "draw"):
                self.snd_gameover.play()
        elif t=="chat":
            if not msg.get("echo"):
                self._append_chat(msg.get("username",""), msg.get("text",""), msg.get("time",""))
        elif t=="cheer":
            self.cheers.append((f"🎉 {msg['from']} cheers for {msg['target']}!",
                                 time.time()+3))
        elif t=="powerup_collected":
            pid=msg.get("player",""); pu=msg.get("powerup","")
            if pid == "__system__" and pu == "bonus_wave":
                self.pu_events.append(("⚡⚡ Bonus power-ups spawned!", time.time()+3))
            else:
                label=PU_DESC.get(pu,pu)
                self.pu_events.append((f"⚡ {pid} got {label}!", time.time()+4))
        elif t=="user_left":
            self._append_chat("","» "+msg["username"]+" left")

    # ── Main loop ─────────────────────────────────────────────────────────────
    def _run(self):
        while True:
            self.clock.tick(FPS)

            if self.phase=="design_pending" and self.username:
                color, km = design_screen(self.screen, self.clock, self.username)
                self.my_color     = color
                self.key_map      = km
                self._design_done = True
                self.net.send({"type":"set_color","color":color})
                if self.game_in_prog:
                    self.phase = "watch_prompt"
                else:
                    self.phase = "lobby"

            self._events()
            self._draw()
            pygame.display.flip()

    # ── Events ────────────────────────────────────────────────────────────────
    def _events(self):
        for ev in pygame.event.get():
            if ev.type==pygame.QUIT: pygame.quit(); sys.exit()

            if self.phase=="login":
                if ev.type==pygame.KEYDOWN:
                    if ev.key==pygame.K_RETURN and self.input_buf.strip():
                        self.net.send({"type":"username","username":self.input_buf.strip(),
                                       "p2p_port":self.p2p_srv.port})
                    elif ev.key==pygame.K_BACKSPACE:
                        self.input_buf=self.input_buf[:-1]
                    elif ev.unicode.isprintable() and len(self.input_buf)<16:
                        self.input_buf+=ev.unicode

            elif self.phase=="lobby":
                if ev.type==pygame.MOUSEBUTTONDOWN:
                    self._lobby_click(ev.pos)

            elif self.phase=="watch_prompt":
                if ev.type==pygame.MOUSEBUTTONDOWN:
                    wb=pygame.Rect(WIN_W//2-130,WIN_H//2+20,120,44)
                    nb=pygame.Rect(WIN_W//2+10, WIN_H//2+20,120,44)
                    if wb.collidepoint(ev.pos):
                        self.net.send({"type":"watch"})
                    elif nb.collidepoint(ev.pos):
                        self.phase="lobby"

            elif self.phase=="challenged":
                if ev.type==pygame.MOUSEBUTTONDOWN:
                    ax=pygame.Rect(WIN_W//2-120,WIN_H//2+40,110,44)
                    dx=pygame.Rect(WIN_W//2+10, WIN_H//2+40,110,44)
                    if ax.collidepoint(ev.pos):
                        self.net.send({"type":"challenge_response","accepted":True})
                    elif dx.collidepoint(ev.pos):
                        self.net.send({"type":"challenge_response","accepted":False})
                        self.challenge_from=None; self.phase="lobby"

            elif self.phase=="waiting_response":
                if ev.type==pygame.MOUSEBUTTONDOWN:
                    cr=pygame.Rect(WIN_W//2-80,WIN_H//2+50,160,44)
                    if cr.collidepoint(ev.pos):
                        self.net.send({"type":"cancel_challenge"})
                        self.challenge_to=None; self.phase="lobby"

            elif self.phase in ("playing","over"):
                if self.chat_active:
                    if ev.type==pygame.KEYDOWN:
                        if ev.key==pygame.K_RETURN:    self._send_chat()
                        elif ev.key==pygame.K_ESCAPE:  self.chat_active=False
                        elif ev.key==pygame.K_BACKSPACE: self.chat_input=self.chat_input[:-1]
                        elif ev.unicode.isprintable() and len(self.chat_input)<80:
                            self.chat_input+=ev.unicode
                else:
                    if ev.type==pygame.KEYDOWN:
                        if ev.key==pygame.K_RETURN:
                            self.chat_active=True
                        elif ev.key in self.key_map and self.role=="in_game":
                            self.net.send({"type":"move","direction":self.key_map[ev.key]})
                        elif ev.key==pygame.K_1 and self.game_state:
                            pids=list(self.game_state["snakes"].keys())
                            if pids: self.net.send({"type":"cheer","target":pids[0]})
                        elif ev.key==pygame.K_2 and self.game_state:
                            pids=list(self.game_state["snakes"].keys())
                            if len(pids)>1: self.net.send({"type":"cheer","target":pids[1]})

    def _lobby_click(self, pos):
        cx = WIN_W//2
        for i, player in enumerate(self.lobby_list):
            uname = player["username"]
            if uname == self.username: continue
            if not self.game_in_prog:
                # Challenge button
                b = pygame.Rect(cx+80, 186+i*62+6, 130, 34)
                if b.collidepoint(pos):
                    self.challenge_err = ""
                    # Open arena picker first
                    chosen_arena = arena_screen(self.screen, self.clock, self.arena_images)
                    self.net.send({"type":"challenge","target":uname,"arena":chosen_arena})
                    return
        # Spectate button — always rendered, only clickable when game is running
        if self.game_in_prog:
            sb = pygame.Rect(cx-115, WIN_H-104, 230, 40)
            if sb.collidepoint(pos):
                self.net.send({"type": "watch"})
                # Phase flips to "playing" when server confirms role:viewer

    def _send_chat(self):
        text = self.chat_input.strip()
        if not text:
            self.chat_active = False
            return
        self.net.send({"type":"chat","text":text})
        self.chat_input = ""
        self.chat_active = False

    # ── Draw dispatcher ───────────────────────────────────────────────────────
    def _draw(self):
        self.screen.fill(BG)
        if   self.phase=="login":            self._draw_login()
        elif self.phase=="design_pending":   self._draw_login()
        elif self.phase=="lobby":            self._draw_lobby()
        elif self.phase=="watch_prompt":     self._draw_lobby(); self._draw_watch_prompt()
        elif self.phase=="challenged":       self._draw_lobby(); self._draw_challenged()
        elif self.phase=="waiting_response": self._draw_lobby(); self._draw_waiting()
        elif self.phase in ("playing","over"):
            self._draw_board(); self._draw_panel()
            if self.phase=="over": self._draw_over()

    # ── Login ─────────────────────────────────────────────────────────────────
    def _draw_login(self):
        cx=WIN_W//2
        if self.bg_image:
            self.screen.blit(self.bg_image,(0,0))
            ov=pygame.Surface((WIN_W,WIN_H),pygame.SRCALPHA)
            ov.fill((0,0,0,155))
            self.screen.blit(ov,(0,0))
        txt(self.screen,self.fb,"🐍  Cobra Arena",(cx,150),GREEN,center=True)
        txt(self.screen,self.fs,"EECE 350 · AUB",(cx,195),GRAY,center=True)
        txt(self.screen,self.fm,"Enter Username:",(cx,270),WHITE,center=True)
        box=pygame.Rect(cx-160,308,320,46)
        pygame.draw.rect(self.screen,DGRAY,box,border_radius=8)
        pygame.draw.rect(self.screen,GREEN,box,2,border_radius=8)
        txt(self.screen,self.fm,self.input_buf+"_",(cx,318),WHITE,center=True)
        txt(self.screen,self.fs,"Press ENTER to connect",(cx,372),GRAY,center=True)
        if self.err_msg:
            txt(self.screen,self.fs,self.err_msg,(cx,410),RED,center=True)

    # ── Lobby ─────────────────────────────────────────────────────────────────
    def _draw_lobby(self):
        cx=WIN_W//2
        txt(self.screen,self.fb,"🐍  Cobra Arena — Lobby",(cx,28),GREEN,center=True)
        status = "⚔ game in progress" if self.game_in_prog else f"online: {len(self.online)}"
        txt(self.screen,self.fs,f"{self.username}  |  {status}",(cx,72),GRAY,center=True)

        txt(self.screen,self.fm,"Player",  (cx-220,138),GRAY)
        txt(self.screen,self.fm,"Wins",    (cx-20,  138),GRAY)
        txt(self.screen,self.fm,"Color",   (cx+60,  138),GRAY)
        txt(self.screen,self.fm,"Action",  (cx+120, 138),GRAY)
        pygame.draw.line(self.screen,DGRAY,(cx-230,163),(cx+240,163))

        if not self.lobby_list:
            txt(self.screen,self.fs,"No other players in lobby…",(cx,195),GRAY,center=True)

        for i,p in enumerate(self.lobby_list):
            uname=p["username"]; col=tuple(p.get("color",[0,200,100])); y=186+i*62
            you=" (you)" if uname==self.username else ""
            txt(self.screen,self.fs,uname+you,(cx-220,y+12),WHITE)
            wins=self.win_counts.get(uname,0)
            txt(self.screen,self.fm,str(wins),(cx-20,y+10),YELLOW if wins>0 else GRAY)
            pygame.draw.rect(self.screen,col,pygame.Rect(cx+60,y+8,34,34),border_radius=6)
            if uname!=self.username and not self.game_in_prog:
                b=pygame.Rect(cx+110,y+6,120,36)
                btn(self.screen,self.fs,"⚔ Challenge",b,color=BLUE,tc=WHITE,hover=mhover(b))

        # ── Spectate box — always visible, enabled only when game is running ──
        pygame.draw.line(self.screen, DGRAY, (cx-230, WIN_H-170), (cx+240, WIN_H-170))
        if self.game_in_prog:
            pl        = " vs ".join(self.game_prog_players) if self.game_prog_players else "Match"
            arena_col = ARENA_COLORS.get(self.current_arena, GREEN)
            txt(self.screen, self.fs, "Match in progress:", (cx, WIN_H-158), GRAY,   center=True)
            txt(self.screen, self.fm, pl,                   (cx, WIN_H-138), YELLOW, center=True)
            txt(self.screen, self.ft, f"Arena: {self.current_arena}",
                                                            (cx, WIN_H-116), arena_col, center=True)
            sb = pygame.Rect(cx-115, WIN_H-104, 230, 40)
            pygame.draw.rect(self.screen, (25, 70, 45), sb, border_radius=8)
            pygame.draw.rect(self.screen, GREEN, sb, 2, border_radius=8)
            lbl = self.fm.render("👁  Spectate Current Match", True, GREEN)
            self.screen.blit(lbl, (sb.centerx-lbl.get_width()//2, sb.centery-lbl.get_height()//2))
        else:
            txt(self.screen, self.fs, "No match running", (cx, WIN_H-150), GRAY, center=True)
            sb = pygame.Rect(cx-115, WIN_H-130, 230, 40)
            pygame.draw.rect(self.screen, DGRAY, sb, border_radius=8)
            pygame.draw.rect(self.screen, (80,85,95), sb, 2, border_radius=8)
            lbl = self.fm.render("👁  Spectate Current Match", True, (90,95,105))
            self.screen.blit(lbl, (sb.centerx-lbl.get_width()//2, sb.centery-lbl.get_height()//2))

        if self.challenge_err:
            txt(self.screen, self.fs, self.challenge_err, (cx, WIN_H-56), RED, center=True)

        # My snake preview
        txt(self.screen,self.fs,"Your snake:",(cx-220,WIN_H-82),GRAY)
        for i in range(6):
            shade=max(40,255-i*38)
            sc=tuple(min(255,int(c*shade/255)) for c in self.my_color)
            pygame.draw.rect(self.screen,sc,pygame.Rect(cx-100+i*44,WIN_H-88,40,40),border_radius=6)

    # ── Watch prompt overlay ──────────────────────────────────────────────────
    def _draw_watch_prompt(self):
        ov=pygame.Surface((WIN_W,WIN_H),pygame.SRCALPHA); ov.fill((0,0,0,170))
        self.screen.blit(ov,(0,0)); cx,cy=WIN_W//2,WIN_H//2
        txt(self.screen,self.fb,"🎮  Game In Progress",(cx,cy-80),YELLOW,center=True)
        pl=" vs ".join(self.game_prog_players)
        txt(self.screen,self.fm,pl,(cx,cy-30),WHITE,center=True)
        arena_col = ARENA_COLORS.get(self.current_arena, GREEN)
        txt(self.screen,self.fs,f"Arena: {self.current_arena}",(cx,cy-5),arena_col,center=True)
        txt(self.screen,self.fs,"Would you like to watch?",(cx,cy+18),GRAY,center=True)
        wb=pygame.Rect(cx-130,cy+40,120,44); nb=pygame.Rect(cx+10,cy+40,120,44)
        btn(self.screen,self.fm,"👁  Watch",wb,color=GREEN,hover=mhover(wb))
        btn(self.screen,self.fm,"✖  No",   nb,color=DGRAY,tc=WHITE,hover=mhover(nb))

    # ── Challenge overlay ─────────────────────────────────────────────────────
    def _draw_challenged(self):
        ov=pygame.Surface((WIN_W,WIN_H),pygame.SRCALPHA); ov.fill((0,0,0,170))
        self.screen.blit(ov,(0,0)); cx,cy=WIN_W//2,WIN_H//2
        txt(self.screen,self.fb,"⚔  Challenge!",(cx,cy-90),YELLOW,center=True)
        txt(self.screen,self.fm,f"{self.challenge_from} wants to battle!",(cx,cy-40),WHITE,center=True)
        arena_col = ARENA_COLORS.get(self.challenge_arena, GREEN)
        txt(self.screen,self.fs,f"Arena: {self.challenge_arena}",(cx,cy-15),arena_col,center=True)
        skin_name = ARENA_SKIN.get(self.challenge_arena,"")
        txt(self.screen,self.fs,f"Snake: {skin_name}",(cx,cy+5),GRAY,center=True)
        ax=pygame.Rect(cx-120,cy+40,110,44); dx=pygame.Rect(cx+10,cy+40,110,44)
        btn(self.screen,self.fm,"✔ Accept", ax,color=GREEN,hover=mhover(ax))
        btn(self.screen,self.fm,"✖ Decline",dx,color=RED,tc=WHITE,hover=mhover(dx))

    # ── Waiting overlay ───────────────────────────────────────────────────────
    def _draw_waiting(self):
        ov=pygame.Surface((WIN_W,WIN_H),pygame.SRCALPHA); ov.fill((0,0,0,170))
        self.screen.blit(ov,(0,0)); cx,cy=WIN_W//2,WIN_H//2
        txt(self.screen,self.fb,"⏳  Challenge Sent",(cx,cy-70),YELLOW,center=True)
        txt(self.screen,self.fm,f"Waiting for {self.challenge_to}…",(cx,cy-20),WHITE,center=True)
        arena_col = ARENA_COLORS.get(self.challenge_arena, GREEN)
        txt(self.screen,self.fs,f"Arena: {self.challenge_arena}",(cx,cy+5),arena_col,center=True)
        cr=pygame.Rect(cx-80,cy+50,160,44)
        btn(self.screen,self.fs,"Cancel",cr,color=DGRAY,tc=WHITE,hover=mhover(cr))

    # ── Game board ────────────────────────────────────────────────────────────
    def _draw_board(self):
        if not self.game_state: return
        gs = self.game_state

        # Arena background image
        bg = self.arena_bg.get(self.current_arena)
        if bg:
            self.screen.blit(bg, (0, 0))
            # Semi-transparent grid overlay so grid lines are visible
            ov = pygame.Surface((GRID_W*CELL, GRID_H*CELL), pygame.SRCALPHA)
            ov.fill((0,0,0,60))
            self.screen.blit(ov, (0,0))
        else:
            self.screen.fill(BG, pygame.Rect(0,0,GRID_W*CELL,GRID_H*CELL))

        # Grid lines
        gc = ARENA_COLORS.get(self.current_arena, (40,50,60))
        gc = tuple(max(0,c-20) for c in gc) + (80,)
        grid_surf = pygame.Surface((GRID_W*CELL, GRID_H*CELL), pygame.SRCALPHA)
        for x in range(0,GRID_W*CELL,CELL):
            pygame.draw.line(grid_surf,(0,0,0,50),(x,0),(x,GRID_H*CELL))
        for y in range(0,GRID_H*CELL,CELL):
            pygame.draw.line(grid_surf,(0,0,0,50),(0,y),(GRID_W*CELL,y))
        self.screen.blit(grid_surf,(0,0))

        # Obstacles — pixel sprites
        for o in gs.get("obstacles",[]):
            px,py = o["pos"]
            ccx = px*CELL + CELL//2
            ccy = py*CELL + CELL//2
            if o["type"] == "rock":
                draw_sprite_rock(self.screen, ccx, ccy, CELL)
            else:
                draw_sprite_fire(self.screen, ccx, ccy, CELL)

        # Pies — pixel sprites
        for p in gs.get("pies",[]):
            px,py = p["pos"]
            ccx = px*CELL + CELL//2
            ccy = py*CELL + CELL//2
            if p["type"] == "apple":
                draw_sprite_apple(self.screen, ccx, ccy, CELL)
            elif p["type"] == "golden_pie":
                draw_sprite_golden_pie(self.screen, ccx, ccy, CELL)
            else:
                draw_sprite_poison(self.screen, ccx, ccy, CELL)

        # Power-ups — pixel sprites
        for pu in gs.get("powerups",[]):
            px,py = pu["pos"]
            ccx = px*CELL + CELL//2
            ccy = py*CELL + CELL//2
            kind = pu["type"]
            if kind == "speed_boost":
                draw_sprite_lightning(self.screen, ccx, ccy, CELL)
            elif kind == "shield":
                draw_sprite_shield(self.screen, ccx, ccy, CELL)
            elif kind == "freeze":
                draw_sprite_snowflake(self.screen, ccx, ccy, CELL)
            else:
                draw_sprite_double_heart(self.screen, ccx, ccy, CELL)

        # Snakes with arena-themed skins
        skin_name = ARENA_SKIN.get(self.current_arena, "")
        for pid,sn in gs.get("snakes",{}).items():
            col = tuple(sn["color"]) if sn["alive"] else (55,62,80)
            alive = sn["alive"]
            has_shield = sn.get("has_shield", False)
            for i,(bx,by) in enumerate(sn["body"]):
                if not(0<=bx<GRID_W and 0<=by<GRID_H): continue
                r=pygame.Rect(bx*CELL+1,by*CELL+1,CELL-2,CELL-2)
                if alive:
                    draw_snake_segment(self.screen, skin_name, col, i, r,
                                       is_head=(i==0), has_shield=has_shield)
                else:
                    pygame.draw.rect(self.screen,(55,62,80),r,border_radius=4)
            if sn["body"]:
                hx,hy=sn["body"][0]
                lbl=self.ft.render(pid[0].upper(),True,WHITE)
                self.screen.blit(lbl,(hx*CELL+5,hy*CELL+3))

        # Overlays
        now=time.time()
        self.cheers=[(t,e) for t,e in self.cheers if e>now]
        for i,(t,_) in enumerate(self.cheers):
            txt(self.screen,self.fs,t,(10,10+i*22),YELLOW)
        self.pu_events=[(t,e) for t,e in self.pu_events if e>now]
        for i,(t,_) in enumerate(self.pu_events):
            txt(self.screen,self.fs,t,(10,10+len(self.cheers)*22+i*22),CYAN)

    # ── HUD Panel ─────────────────────────────────────────────────────────────
    def _draw_panel(self):
        px=GRID_W*CELL; cy_ref=px+PANEL_W//2
        pygame.draw.rect(self.screen,PANEL_BG,(px,0,PANEL_W,WIN_H))
        y=10

        txt(self.screen,self.fm,"Cobra Arena",(cy_ref,y),GREEN,center=True); y+=22
        # Arena name in themed color
        ac=ARENA_COLORS.get(self.current_arena,GREEN)
        txt(self.screen,self.fs,self.current_arena,(cy_ref,y),ac,center=True); y+=20
        # Snake skin name
        skin=ARENA_SKIN.get(self.current_arena,"")
        txt(self.screen,self.ft,skin,(cy_ref,y),GRAY,center=True); y+=18

        if self.game_state:
            tl=int(self.game_state.get("time_left",0))
            tc=RED if tl<20 else YELLOW if tl<40 else WHITE
            txt(self.screen,self.fs,f"⏱  {tl}s remaining",(px+10,y),tc); y+=26
        pygame.draw.line(self.screen,DGRAY,(px+10,y),(px+PANEL_W-10,y)); y+=8

        if self.game_state:
            for pid,sn in self.game_state.get("snakes",{}).items():
                col=tuple(sn["color"]) if sn["alive"] else GRAY
                tag=" ◀ YOU" if pid==self.username else ""
                txt(self.screen,self.fs,f"🐍 {pid}{tag}",(px+10,y),col); y+=22
                hp=max(0,min(200,sn["health"]))
                bw=PANEL_W-24
                pygame.draw.rect(self.screen,DGRAY,pygame.Rect(px+12,y,bw,12),border_radius=4)
                bc=GREEN if hp>60 else YELLOW if hp>30 else RED
                pygame.draw.rect(self.screen,bc,pygame.Rect(px+12,y,int(bw*hp/200),12),border_radius=4)
                txt(self.screen,self.ft,f"HP:{hp}",(px+14,y-1),WHITE); y+=16
                txt(self.screen,self.ft,f"Score:{sn.get('score',0)}",(px+14,y),GRAY); y+=18
                effects=sn.get("effects",{})
                if sn.get("has_shield"):
                    txt(self.screen,self.ft,"🛡 Shielded",(px+14,y),CYAN); y+=15
                if sn.get("double_next"):
                    txt(self.screen,self.ft,"2× Next Pie",(px+14,y),YELLOW); y+=15
                for eff,rem in effects.items():
                    if eff in PU_DESC:
                        bar_col=PU_COLORS.get(eff,(200,200,200))
                        label=PU_LABELS.get(eff,eff)
                        txt(self.screen,self.ft,f"⚡{label} {rem:.0f}s",(px+14,y),bar_col); y+=15
                pygame.draw.line(self.screen,DGRAY,(px+10,y+2),(px+PANEL_W-10,y+2)); y+=10

        txt(self.screen,self.ft,"ITEMS:  A=Apple  G=Golden  P=Poison",(px+8,y),GRAY); y+=14
        txt(self.screen,self.ft,"OBS:   R=Rock  F=Fire",(px+8,y),GRAY); y+=14
        txt(self.screen,self.ft,"POWER: SPD SHD FRZ 2xH",(px+8,y),CYAN); y+=14
        role_hint="Move: Arrow/WASD keys" if self.role=="in_game" else "👁 Viewer mode"
        txt(self.screen,self.ft,role_hint,(px+8,y),GRAY); y+=14
        txt(self.screen,self.ft,"1/2=Cheer  ENTER=Chat",(px+8,y),GRAY); y+=18

        pygame.draw.line(self.screen,DGRAY,(px+10,y),(px+PANEL_W-10,y)); y+=6
        txt(self.screen,self.ft,"CHAT",(px+10,y),GREEN); y+=18

        chat_h=WIN_H-y-52
        pygame.draw.rect(self.screen,CHAT_BG,pygame.Rect(px+6,y,PANEL_W-12,chat_h),border_radius=4)
        visible=self.chat_log[-(chat_h//17):]
        for i,entry in enumerate(visible):
            user=entry.get("username",""); text=entry.get("text","")
            line=f"{user}: {text}" if user else text
            txt(self.screen,self.ft,line[:42],(px+10,y+4+i*17),WHITE)

        iy=WIN_H-48
        ib=pygame.Rect(px+6,iy,PANEL_W-12,32)
        bc=GREEN if self.chat_active else DGRAY
        pygame.draw.rect(self.screen,CHAT_BG,ib,border_radius=4)
        pygame.draw.rect(self.screen,bc,ib,1,border_radius=4)
        prompt=self.chat_input+("_" if self.chat_active else "")
        txt(self.screen,self.ft,prompt[:42],(px+10,iy+8),WHITE)

    # ── Game over overlay ─────────────────────────────────────────────────────
    def _draw_over(self):
        ov=pygame.Surface((WIN_W,WIN_H),pygame.SRCALPHA); ov.fill((0,0,0,175))
        self.screen.blit(ov,(0,0)); cx,cy=WIN_W//2,WIN_H//2
        if   self.winner==self.username: msg,col="🏆  YOU WIN!",GREEN
        elif self.winner=="draw":        msg,col="🤝  DRAW!",YELLOW
        else:                            msg,col=f"💀  {self.winner} wins!",RED
        txt(self.screen,self.fb,msg,(cx,cy-90),col,center=True)
        if self.over_reason:
            txt(self.screen,self.fs,self.over_reason,(cx,cy-48),GRAY,center=True)
        if self.game_state:
            for i,(pid,sn) in enumerate(self.game_state["snakes"].items()):
                line=f"{pid}:  HP {sn['health']}   Score {sn.get('score',0)}"
                txt(self.screen,self.fm,line,(cx,cy+i*40),WHITE,center=True)
        txt(self.screen,self.fs,"Returning to lobby in 5 s…",(cx,cy+140),GRAY,center=True)


# ── Entry ─────────────────────────────────────────────────────────────────────
if __name__=="__main__":
    if len(sys.argv)<3: print("Usage: python client.py <ip> <port>"); sys.exit(1)
    Client(sys.argv[1], int(sys.argv[2]))
