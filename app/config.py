import os,json,tempfile
from pathlib import Path, PureWindowsPath
from pydantic import BaseModel, Field, field_validator
MAPPINGS={'ControlNet':'ControlNet','ControlNet Preprocessor':'ControlNetPreprocessor','Diffusers':'diffusers','Textual Inversion / Embedding':'embeddings','Upscaler / ESRGAN':'ESRGAN','LoRA':'Lora','Checkpoint':'Stable-diffusion','Text Encoder':'text_encoder','VAE':'VAE'}
class Settings(BaseModel):
    forge_path: str=r'Z:\StableDiffusion\sd-webui-forge-classic'
    model_root: str=r'Z:\StableDiffusion\sd-webui-forge-classic\models'
    port: int=Field(8000,ge=1024,le=65535)
    concurrency: int=Field(2,ge=1,le=16)
    preferred_weight: float=0.8
    webp_width: int=Field(416,ge=1,le=4096)
    webp_height: int=Field(608,ge=1,le=4096)
    webp_quality: int=Field(50,ge=0,le=100)
    frame_duration: int=Field(1000,ge=1,le=60000)
    webp_loop: int=Field(0,ge=0,le=65535)
    base_model_mappings: dict[str,str]=Field(default_factory=lambda:{"SD 1.5":"sd1","SDXL 1.0":"xl","Pony":"xl","Illustrious":"xl","Illustrious XL":"xl","SD 2.1":"sd2"})
    mappings: dict[str,str]=Field(default_factory=lambda:dict(MAPPINGS))
    @field_validator('forge_path','model_root')
    @classmethod
    def absolute(cls,v):
        if not (Path(v).is_absolute() or PureWindowsPath(v).is_absolute()): raise ValueError('Use an absolute path')
        return v
    @field_validator('mappings')
    @classmethod
    def safe_mapping(cls,v):
        for name in v.values():
            if not name or name in ('.','..') or any(c in name for c in '/\\:<>|?*"') or name.endswith((' ','.')) or PureWindowsPath(name).is_reserved(): raise ValueError('Mappings must be safe single directory names')
        return v
class Config:
    def __init__(self,root):
        self.root=Path(root).resolve(); self.file=self.root/'config/settings.json'
        for folder in ('config','database','downloads/temporary','logs','backups'): (self.root/folder).mkdir(parents=True,exist_ok=True)
        self.db=self.root/'database/models.db'
        if not self.file.exists(): self.save(Settings())
    def load(self): return Settings.model_validate_json(self.file.read_text(encoding='utf-8'))
    def save(self,s):
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=self.file.parent,delete=False) as f:
            f.write(s.model_dump_json(indent=2)); tmp=f.name
        try: os.replace(tmp,self.file)
        finally: Path(tmp).unlink(missing_ok=True)
    def validate_paths(self):
        s=self.load(); p=Path(s.model_root)
        exists=p.is_dir(); parent=p
        while not parent.exists() and parent!=parent.parent: parent=parent.parent
        native=p.is_absolute()
        return {'forge_exists':Path(s.forge_path).is_dir(),'model_root_exists':exists,'model_root_creatable':native and not p.exists() and parent.is_dir() and os.access(parent,os.W_OK),'model_root':s.model_root}
