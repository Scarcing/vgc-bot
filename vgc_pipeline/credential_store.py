"""User-scoped Windows Credential Manager storage; never print credential blobs."""
import argparse
import ctypes
from ctypes import wintypes
import getpass

TARGET='vgc-bot/Showdown/babayagarte'


class Credential(ctypes.Structure):
    _fields_=[('Flags',wintypes.DWORD),('Type',wintypes.DWORD),('TargetName',wintypes.LPWSTR),
        ('Comment',wintypes.LPWSTR),('LastWritten',wintypes.FILETIME),('CredentialBlobSize',wintypes.DWORD),
        ('CredentialBlob',ctypes.POINTER(ctypes.c_ubyte)),('Persist',wintypes.DWORD),('AttributeCount',wintypes.DWORD),
        ('Attributes',ctypes.c_void_p),('TargetAlias',wintypes.LPWSTR),('UserName',wintypes.LPWSTR)]


def api():
    lib=ctypes.WinDLL('advapi32',use_last_error=True)
    lib.CredWriteW.argtypes=[ctypes.POINTER(Credential),wintypes.DWORD]
    lib.CredReadW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,ctypes.POINTER(ctypes.POINTER(Credential))]
    lib.CredFree.argtypes=[ctypes.c_void_p]
    lib.CredDeleteW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD]
    return lib


def store(password):
    data=password.encode('utf-16-le');buffer=(ctypes.c_ubyte*len(data)).from_buffer_copy(data)
    credential=Credential();credential.Type=1;credential.TargetName=TARGET;credential.UserName='babayagarte'
    credential.CredentialBlobSize=len(data);credential.CredentialBlob=buffer;credential.Persist=2
    if not api().CredWriteW(ctypes.byref(credential),0):raise ctypes.WinError(ctypes.get_last_error())


def read():
    lib=api();pointer=ctypes.POINTER(Credential)()
    if not lib.CredReadW(TARGET,1,0,ctypes.byref(pointer)):raise ctypes.WinError(ctypes.get_last_error())
    try:return ctypes.string_at(pointer.contents.CredentialBlob,pointer.contents.CredentialBlobSize).decode('utf-16-le')
    finally:lib.CredFree(pointer)


def delete():
    if not api().CredDeleteW(TARGET,1,0) and ctypes.get_last_error()!=1168:raise ctypes.WinError(ctypes.get_last_error())


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('command',choices=['store','check','delete']);a=p.parse_args()
    if a.command=='store':store(getpass.getpass('Showdown password (hidden): '));print('Saved in Windows Credential Manager for this user.')
    elif a.command=='check':read();print('Credential available; secret not displayed.')
    else:delete();print('Credential removed.')
